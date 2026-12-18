"""Persist and reconcile software assignments for opsi client groups."""

import hashlib
import json
from threading import Event, Thread

from opsiconfd.backend import get_unprotected_backend
from opsiconfd.config import config
from opsiconfd.redis import redis_client
from sqlalchemy import text

from .logger import get_logger
from .software_assignments import SoftwareRule, needs_setup, resolve_assignments
from .utils import get_depot_of_client, mysql

logger = get_logger()
KIOSK_CONFIG = "software-on-demand.product-group-ids"
RULES = "WEBGUI_SOFTWARE_RULE_V1"
QUEUE = "WEBGUI_SOFTWARE_QUEUE_V1"
RESULT = "WEBGUI_SOFTWARE_RESULT_V1"
stop = Event()
worker: Thread | None = None


def install_schema() -> None:
	with mysql.session() as session:
		session.execute(text(f"""CREATE TABLE IF NOT EXISTS {RULES} (
			client_group VARCHAR(255) NOT NULL, delivery VARCHAR(16) NOT NULL,
			target_type VARCHAR(16) NOT NULL, target_id VARCHAR(255) NOT NULL,
			PRIMARY KEY (client_group, delivery, target_type, target_id)
		) ENGINE=InnoDB"""))
		session.execute(text(f"""CREATE TABLE IF NOT EXISTS {QUEUE} (
			client_id VARCHAR(255) PRIMARY KEY, generation BIGINT NOT NULL DEFAULT 1,
			ready_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
		) ENGINE=InnoDB"""))
		session.execute(text(f"""CREATE TABLE IF NOT EXISTS {RESULT} (
			client_id VARCHAR(255) PRIMARY KEY, checked_at DATETIME NULL,
			result LONGTEXT NULL, kiosk_owned BOOLEAN NOT NULL DEFAULT FALSE,
			kiosk_inherited BOOLEAN NOT NULL DEFAULT FALSE, kiosk_groups LONGTEXT NULL
		) ENGINE=InnoDB"""))
		if not session.execute(text(f"SHOW COLUMNS FROM {RESULT} WHERE Field = 'kiosk_groups'")).first():
			session.execute(text(f"ALTER TABLE {RESULT} ADD COLUMN kiosk_groups LONGTEXT NULL"))
		for operation, condition in (
			("INSERT", "TRUE"),
			("UPDATE", """NOT (OLD.productId <=> NEW.productId AND OLD.depotId <=> NEW.depotId
				AND OLD.productVersion <=> NEW.productVersion AND OLD.packageVersion <=> NEW.packageVersion)"""),
		):
			session.execute(text(f"""CREATE TRIGGER IF NOT EXISTS webgui_assignment_depot_{operation.lower()}_v1
				AFTER {operation} ON PRODUCT_ON_DEPOT FOR EACH ROW
				INSERT INTO {QUEUE} (client_id)
				SELECT DISTINCT membership.objectId
				FROM {RULES} rule
				JOIN OBJECT_TO_GROUP membership ON membership.groupType = 'HostGroup'
					AND membership.groupId = rule.client_group
				JOIN HOST client ON client.hostId = membership.objectId AND client.type = 'OpsiClient'
				JOIN HOST depot ON depot.hostId = NEW.depotId
				LEFT JOIN CONFIG_STATE depot_state ON depot_state.objectId = client.hostId
					AND depot_state.configId = 'clientconfig.depot.id'
				WHERE ({condition}) AND rule.delivery = 'automatic'
				AND (
					(rule.target_type = 'product' AND rule.target_id = NEW.productId)
					OR (rule.target_type = 'product_group' AND EXISTS (
						SELECT 1 FROM OBJECT_TO_GROUP products WHERE products.groupType = 'ProductGroup'
						AND products.groupId = rule.target_id AND products.objectId = NEW.productId
					))
				)
				AND COALESCE(
					NULLIF(CASE WHEN JSON_VALID(depot_state.`values`)
						THEN JSON_UNQUOTE(JSON_EXTRACT(depot_state.`values`, '$[0]')) END, ''),
					CASE WHEN depot.type = 'OpsiConfigserver' THEN depot.hostId END
				) = NEW.depotId
				ON DUPLICATE KEY UPDATE generation = generation + 1, ready_at = CURRENT_TIMESTAMP"""))
		for operation, rows in (("INSERT", ("NEW",)), ("DELETE", ("OLD",)), ("UPDATE", ("OLD", "NEW"))):
			affected = " UNION ".join(f"""
				SELECT {row}.objectId FROM {RULES}
				WHERE {row}.groupType = 'HostGroup' AND client_group = {row}.groupId
				UNION SELECT membership.objectId FROM OBJECT_TO_GROUP membership
				JOIN {RULES} rule ON rule.client_group = membership.groupId
				WHERE membership.groupType = 'HostGroup' AND {row}.groupType = 'ProductGroup'
				AND rule.target_type = 'product_group' AND rule.target_id = {row}.groupId
			""" for row in rows)
			session.execute(text(f"""CREATE TRIGGER IF NOT EXISTS webgui_assignment_membership_{operation.lower()}_v1
				AFTER {operation} ON OBJECT_TO_GROUP FOR EACH ROW
				INSERT INTO {QUEUE} (client_id)
				{affected}
				ON DUPLICATE KEY UPDATE generation = generation + 1, ready_at = CURRENT_TIMESTAMP"""))
		session.execute(text(f"""CREATE TRIGGER IF NOT EXISTS webgui_assignment_group_delete_v1
			BEFORE DELETE ON `GROUP` FOR EACH ROW
			BEGIN
				INSERT INTO {QUEUE} (client_id)
				SELECT DISTINCT membership.objectId FROM OBJECT_TO_GROUP membership
				JOIN {RULES} rule ON rule.client_group = membership.groupId
				WHERE membership.groupType = 'HostGroup'
				AND ((OLD.type = 'HostGroup' AND membership.groupId = OLD.groupId)
					OR (OLD.type = 'ProductGroup' AND rule.target_type = 'product_group' AND rule.target_id = OLD.groupId))
				ON DUPLICATE KEY UPDATE generation = generation + 1, ready_at = CURRENT_TIMESTAMP;
				DELETE FROM {RULES} WHERE (OLD.type = 'HostGroup' AND client_group = OLD.groupId)
					OR (OLD.type = 'ProductGroup' AND target_type = 'product_group' AND target_id = OLD.groupId);
			END"""))


def rules_for(group: str | None = None) -> list[SoftwareRule]:
	with mysql.session() as session:
		where = "WHERE client_group = :group" if group is not None else ""
		rows = session.execute(text(f"SELECT * FROM {RULES} {where}"), {"group": group}).mappings()
		return [SoftwareRule(**row) for row in rows]


def enqueue(session, clients: list[str]) -> None:
	if clients:
		session.execute(text(f"""INSERT INTO {QUEUE} (client_id) VALUES (:client)
			ON DUPLICATE KEY UPDATE generation = generation + 1, ready_at = CURRENT_TIMESTAMP"""),
			[{"client": client} for client in sorted(set(clients))])


def members(api, group: str, kind: str) -> list[str]:
	return sorted(entry.objectId for entry in api.objectToGroup_getObjects(groupType=kind, groupId=group))


def client_plan(api, client: str, replacement: tuple[str, list[SoftwareRule]] | None = None) -> dict:
	# opsi returns group ids in lower case, rules keep the spelling of the WebGUI: compare case-insensitively
	groups = {entry.groupId.lower() for entry in api.objectToGroup_getObjects(groupType="HostGroup", objectId=client)}
	rules = [rule for rule in rules_for() if rule.client_group.lower() in groups]
	if replacement:
		group, new_rules = replacement
		rules = [rule for rule in rules if rule.client_group.lower() != group.lower()] + new_rules
	product_groups = {
		group: members(api, group, "ProductGroup")
		for group in sorted({rule.target_id for rule in rules if rule.target_type == "product_group"})
	}
	resolved = resolve_assignments(groups, rules, product_groups)
	products = {item.productId: item for item in api.productOnClient_getObjects(clientId=client)}
	depot_id = get_depot_of_client(client)
	depot_products = {item.productId: (item.productVersion, item.packageVersion)
		for item in api.productOnDepot_getObjects(depotId=depot_id)}
	status = {}
	for product in resolved["automatic"].keys() | resolved["kiosk"].keys():
		item = products.get(product)
		state = item.installationStatus if item else None
		pending = item.actionRequest if item else None
		version = (item.productVersion, item.packageVersion) if item else None
		status[product] = {
			"installationStatus": state, "actionRequest": pending,
			"setup": product in resolved["automatic"] and needs_setup(state, pending, version, depot_products.get(product)),
			"available": product in depot_products,
			"requiresSetup": product in resolved["automatic"] and needs_setup(state, None, version, depot_products.get(product)),
		}
	kiosk_products = resolved["kiosk"].keys() - resolved["automatic"].keys()
	kiosk_groups = {
		rule.target_id for rule in rules
		if rule.delivery == "kiosk" and rule.target_type == "product_group"
		and set(product_groups[rule.target_id]) <= kiosk_products
	}
	grouped = {product for group in kiosk_groups for product in product_groups[group]}
	return {
		"depot": depot_id,
		"rules": [{"group": rule.client_group, "delivery": rule.delivery, "type": rule.target_type, "id": rule.target_id,
			"products": product_groups.get(rule.target_id, []) if rule.target_type == "product_group" else [rule.target_id]}
			for rule in rules],
		"products": status,
		"sources": {delivery: {product: sorted(sources) for product, sources in entries.items()}
			for delivery, entries in resolved.items()},
		"kiosk": sorted(kiosk_products),
		"kioskGroups": sorted(kiosk_groups),
		"kioskStandalone": sorted(kiosk_products - grouped),
	}


def kiosk_selection(client: str) -> tuple[str, set[str], bool]:
	"""Identify kiosk values from earlier reconciliations, including synthetic groups."""
	synthetic = "webgui-kiosk-" + hashlib.sha256(client.encode()).hexdigest()[:20]
	with mysql.session() as session:
		record = session.execute(text(f"SELECT kiosk_owned, kiosk_inherited, kiosk_groups FROM {RESULT} WHERE client_id=:client"),
			{"client": client}).mappings().first()
	owned = set(json.loads(record["kiosk_groups"] or "[]")) if record else set()
	if record and record["kiosk_owned"]:
		owned.add(synthetic)
	return synthetic, owned, bool(record and record["kiosk_inherited"])


def preview_kiosk(api, client: str, plan: dict, config) -> dict:
	"""Compare the effective kiosk parameter and group members with the requested state."""
	synthetic, owned, inherited = kiosk_selection(client)
	requested = set(plan["kioskGroups"])
	if config is None:
		return {
			"missingKioskConfig": bool(requested or plan["kiosk"] or owned),
			"kioskGroupsAdded": sorted(requested), "kioskGroupsRemoved": [],
			"kioskAdded": plan["kiosk"], "kioskRemoved": [],
		}
	states = api.configState_getObjects(configId=KIOSK_CONFIG, objectId=client)
	defaults = set(config.defaultValues or [])
	current = set(states[0].values or []) if states else defaults
	independent = current - owned
	if inherited or not states:
		independent |= defaults
	groups = {group: set(members(api, group, "ProductGroup")) for group in current | independent}
	current_products = {product for group in current for product in groups[group]}
	wanted_products = set(plan["kiosk"]) | {product for group in independent for product in groups[group]}
	return {
		"missingKioskConfig": False,
		"kioskGroupsAdded": sorted(requested - current),
		"kioskGroupsRemoved": sorted((current & owned) - independent - requested - {synthetic}),
		"kioskAdded": sorted(wanted_products - current_products),
		"kioskRemoved": sorted(current_products - wanted_products),
	}


def apply_kiosk(api, client: str, products: list[str], groups: list[str] | None = None) -> None:
	"""Keep explicitly managed kiosk values separate from existing client values."""
	synthetic, previous, inherited = kiosk_selection(client)
	requested = set(groups or [])
	if products:
		requested.add(synthetic)
	if not requested and not previous:
		return

	configs = api.config_getObjects(id=KIOSK_CONFIG)
	if not configs:
		raise RuntimeError(f"Missing opsi configuration {KIOSK_CONFIG}")
	cfg = configs[0]
	states = api.configState_getObjects(configId=KIOSK_CONFIG, objectId=client)
	defaults = list(cfg.defaultValues or [])
	values = list(states[0].values) if states else defaults[:]
	inherited = not states or inherited
	# Keep pre-existing explicit and default values outside our ownership.
	independent = [value for value in values if value not in previous]
	if inherited:
		independent = list(dict.fromkeys([*defaults, *independent]))
	owned = requested - set(independent)
	if products:
		description = f"WebGUI kiosk assignment for {client}"
		existing = api.group_getObjects(type="ProductGroup", id=synthetic)
		if existing and existing[0].description != description:
			raise RuntimeError(f"Kiosk group {synthetic} already exists and is managed independently")
		if not existing:
			api.group_createProductGroup(synthetic, description=description)
		current = set(members(api, synthetic, "ProductGroup"))
		if added := sorted(set(products) - current):
			api.objectToGroup_createObjects([{"groupType": "ProductGroup", "groupId": synthetic, "objectId": product} for product in added])
		if removed := sorted(current - set(products)):
			api.objectToGroup_delete(groupType="ProductGroup", groupId=synthetic, objectId=removed)
		owned.add(synthetic)

	# Record both previous and newly claimed values before writing the config state so a failed run can retry.
	with mysql.session() as session:
		session.execute(text(f"""INSERT INTO {RESULT} (client_id, kiosk_owned, kiosk_inherited, kiosk_groups)
			VALUES (:client, :synthetic, :inherited, :groups) ON DUPLICATE KEY UPDATE
			kiosk_owned=VALUES(kiosk_owned), kiosk_inherited=VALUES(kiosk_inherited), kiosk_groups=VALUES(kiosk_groups)"""),
			{"client": client, "synthetic": synthetic in (previous | owned), "inherited": inherited,
			"groups": json.dumps(sorted((previous | owned) - {synthetic}))})
	possible = list(cfg.possibleValues or [])
	wanted_possible = list(dict.fromkeys([*possible, *sorted(requested)]))
	if wanted_possible != possible:
		cfg.possibleValues = wanted_possible
		api.config_updateObject(cfg)
	wanted = list(dict.fromkeys([*independent, *sorted(requested)]))
	if states and inherited and not owned and set(wanted) == set(defaults):
		api.configState_delete(KIOSK_CONFIG, client)
	elif wanted != values:
		api.configState_create(KIOSK_CONFIG, client, wanted)
	if synthetic in previous and synthetic not in requested:
		if synthetic in (cfg.possibleValues or []):
			cfg.possibleValues = [value for value in cfg.possibleValues if value != synthetic]
			api.config_updateObject(cfg)
		api.group_delete(synthetic)
	with mysql.session() as session:
		session.execute(text(f"""UPDATE {RESULT} SET kiosk_owned=:synthetic, kiosk_inherited=:inherited, kiosk_groups=:groups
			WHERE client_id=:client"""), {"client": client, "synthetic": synthetic in owned,
			"inherited": inherited and bool(owned), "groups": json.dumps(sorted(owned - {synthetic}))})


def reconcile(api, client: str) -> dict:
	if not api.host_getObjects(type="OpsiClient", id=client):
		apply_kiosk(api, client, [])
		return {"removed": True}
	plan = client_plan(api, client)
	result: dict = {"setup": [], "errors": {}}
	for product, state in plan["products"].items():
		if product in plan["sources"]["automatic"] and not state["available"]:
			result["errors"][product] = "Product unavailable on assigned depot"
		elif state["setup"]:
			try:
				# Earlier dependency resolution may already have scheduled this product.
				current = api.productOnClient_getObjects(clientId=client, productId=product)
				if not current or current[0].actionRequest in (None, "", "none"):
					api.setProductActionRequestWithDependencies(product, client, "setup")
					result["setup"].append(product)
			except Exception as error:
				result["errors"][product] = str(error)
	try:
		apply_kiosk(api, client, plan["kioskStandalone"], plan["kioskGroups"])
	except Exception as error:
		result["errors"]["kiosk"] = str(error)
	return result


def run_worker() -> None:
	while not stop.wait(2):
		try:
			with redis_client() as redis:
				lock = redis.lock(config.redis_key("webgui") + ":software-assignment", timeout=600, blocking=False)
				if not lock.acquire():
					continue
				try:
					process_pending()
				finally:
					lock.release()
		except Exception:
			logger.exception("Software assignment queue processing failed")


def process_pending() -> None:
	with mysql.session() as session:
		rows = session.execute(text(f"""SELECT client_id, generation FROM {QUEUE}
			WHERE ready_at <= CURRENT_TIMESTAMP ORDER BY ready_at, client_id LIMIT 20""")).fetchall()
	api = get_unprotected_backend()
	for client, generation in rows:
		if stop.is_set():
			break
		try:
			result = reconcile(api, client)
		except Exception as error:
			result = {"errors": {"client": str(error)}}
		params = {"client": client, "generation": generation, "result": json.dumps(result)}
		with mysql.session() as session:
			session.execute(text(f"""INSERT INTO {RESULT} (client_id, checked_at, result)
				VALUES (:client, CURRENT_TIMESTAMP, :result)
				ON DUPLICATE KEY UPDATE checked_at=CURRENT_TIMESTAMP, result=VALUES(result)"""), params)
			if result.get("errors"):
				session.execute(text(f"""UPDATE {QUEUE} SET ready_at=DATE_ADD(CURRENT_TIMESTAMP, INTERVAL 60 SECOND)
					WHERE client_id=:client AND generation=:generation"""), params)
			else:
				session.execute(text(f"DELETE FROM {QUEUE} WHERE client_id=:client AND generation=:generation"), params)


def start_worker() -> None:
	global worker
	if worker and worker.is_alive():
		return
	with redis_client() as redis, redis.lock(config.redis_key("webgui") + ":software-assignment-schema", timeout=60):
		install_schema()
	stop.clear()
	worker = Thread(target=run_worker, name="webgui-software-assignments", daemon=True)
	worker.start()


def stop_worker() -> None:
	stop.set()
	if worker:
		worker.join(timeout=5)


def worker_ready() -> bool:
	return bool(worker and worker.is_alive() and not stop.is_set())
