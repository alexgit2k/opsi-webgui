"""Administrative endpoints for client-group software assignments."""

import hashlib
import json
from dataclasses import asdict
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import text

from ..assignment_service import KIOSK_CONFIG, QUEUE, RESULT, RULES, client_plan, enqueue, members, preview_kiosk, rules_for, worker_ready
from ..software_assignments import SoftwareRule
from ..utils import (
	backend,
	depot_access_configured,
	get_username,
	host_group_access_configured,
	mysql,
	opsi_server_write_check,
	product_group_access_configured,
	read_only_check,
)

api_router = APIRouter(prefix="/api/opsidata/software-assignments")


class Selection(BaseModel):
	delivery: Literal["automatic", "kiosk"]
	target_type: Literal["product", "product_group"]
	target_id: str


class RuleChange(BaseModel):
	rules: list[Selection]
	confirmation: str | None = None


def require_full_scope() -> None:
	user = get_username()
	if host_group_access_configured(user) or product_group_access_configured(user) or depot_access_configured(user):
		raise HTTPException(403, "Software assignments require unrestricted client, product and depot access")
	if not worker_ready():
		raise HTTPException(503, "Software assignment processing is unavailable. See the opsiconfd log.")


def require_group(group: str) -> None:
	if not backend.group_getObjects(type="HostGroup", id=group):
		raise HTTPException(404, "Client group not found")


def require_client(client: str) -> None:
	if not backend.host_getObjects(type="OpsiClient", id=client):
		raise HTTPException(404, "Client not found")


def catalog() -> dict:
	products = {item.id: item.name or item.id for item in backend.product_getObjects()}
	return {
		"product": [{"id": product_id, "label": products[product_id]} for product_id in sorted(products)],
		"product_group": [{"id": item.id, "label": item.id} for item in backend.group_getObjects(type="ProductGroup")
			if not item.id.startswith("webgui-kiosk-")],
	}


@api_router.get("/groups/{group}")
def get_group_rules(group: str) -> dict:
	require_full_scope()
	require_group(group)
	choices = catalog()
	group_members: dict[str, list[str]] = {item["id"]: [] for item in choices["product_group"]}
	products = {item["id"] for item in choices["product"]}
	for entry in backend.objectToGroup_getObjects(groupType="ProductGroup"):
		if entry.groupId in group_members and entry.objectId in products:
			group_members[entry.groupId].append(entry.objectId)
	return {"rules": [asdict(rule) for rule in rules_for(group)], "catalog": choices, "groupMembers": group_members}


@api_router.get("/groups/{group}/status")
def get_group_status(group: str) -> dict:
	require_full_scope()
	require_group(group)
	with mysql.session() as session:
		rows = session.execute(text(f"""SELECT m.objectId AS client, r.checked_at, r.result,
			q.client_id AS queued FROM OBJECT_TO_GROUP m
			LEFT JOIN {RESULT} r ON r.client_id=m.objectId
			LEFT JOIN {QUEUE} q ON q.client_id=m.objectId
			WHERE m.groupType='HostGroup' AND m.groupId=:group"""), {"group": group}).mappings()
		statuses = {}
		for row in rows:
			result = json.loads(row["result"]) if row["result"] else {}
			statuses[row["client"]] = {
				"checkedAt": row["checked_at"],
				"pending": row["queued"] is not None,
				"errors": result.get("errors", {}),
			}
		return statuses


@api_router.post("/groups/{group}/rules")
@read_only_check
@opsi_server_write_check
def change_group_rules(request: Request, group: str, change: RuleChange) -> dict:
	require_full_scope()
	require_group(group)
	available = {kind: {item["id"] for item in items} for kind, items in catalog().items()}
	rules = sorted(
		{SoftwareRule(group, entry.delivery, entry.target_type, entry.target_id) for entry in change.rules},
		key=lambda rule: (rule.delivery, rule.target_type, rule.target_id),
	)
	if any(rule.target_id not in available[rule.target_type] for rule in rules):
		raise HTTPException(422, "A selected product or product group no longer exists")
	clients = members(backend, group, "HostGroup")
	plans = []
	kiosk_configs = backend.config_getObjects(id=KIOSK_CONFIG)
	kiosk_config = kiosk_configs[0] if kiosk_configs else None
	for client in clients:
		after = client_plan(backend, client, (group, rules))
		automatic = after["sources"]["automatic"]
		kiosk_products = set(after["kiosk"])
		assigned = set(automatic) | kiosk_products
		open_requests = [
			{"product": product, "action": action, "blocksSetup": after["products"][product]["requiresSetup"] and action != "setup"}
			for product in sorted(assigned)
			if (action := after["products"][product]["actionRequest"]) not in (None, "", "none")
		]
		plans.append({
			"client": client,
			"depot": after["depot"],
			"missingDepot": sorted(product for product in assigned if not after["products"][product]["available"]),
			"openRequests": open_requests,
			"emptyGroups": sorted({rule["id"] for rule in after["rules"]
				if rule["group"] == group and rule["type"] == "product_group" and not rule["products"]}),
			"kioskAutomatic": sorted(set(automatic) & set(after["sources"]["kiosk"])),
			"setup": sorted(product for product, state in after["products"].items() if state["setup"]),
			**preview_kiosk(backend, client, after, kiosk_config),
		})
	current = sorted((rule.delivery, rule.target_type, rule.target_id) for rule in rules_for(group))
	payload = [group, current, [asdict(rule) for rule in rules], plans]
	confirmation = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
	if change.confirmation is None:
		return {"confirmation": confirmation, "clients": plans}
	if change.confirmation != confirmation:
		raise HTTPException(409, "Assignments changed since the preview. Generate a new preview.")
	with mysql.session() as session:
		record = session.execute(text("SELECT groupId FROM `GROUP` WHERE type='HostGroup' AND groupId=:group FOR UPDATE"),
			{"group": group}).first()
		if not record:
			raise HTTPException(404, "Client group not found")
		latest = session.execute(text(f"""SELECT delivery, target_type, target_id FROM {RULES}
			WHERE client_group=:group FOR UPDATE"""), {"group": group})
		if sorted(tuple(row) for row in latest) != current:
			raise HTTPException(409, "Assignments changed since the preview. Generate a new preview.")
		session.execute(text(f"DELETE FROM {RULES} WHERE client_group=:group"), {"group": group})
		if rules:
			session.execute(text(f"""INSERT INTO {RULES} (client_group, delivery, target_type, target_id)
				VALUES (:client_group, :delivery, :target_type, :target_id)"""), [asdict(rule) for rule in rules])
		current_members = session.execute(text("""SELECT objectId FROM OBJECT_TO_GROUP
			WHERE groupType='HostGroup' AND groupId=:group"""), {"group": group}).scalars().all()
		clients = sorted(set(clients) | set(current_members))
		enqueue(session, clients)
	return {"queued": len(clients)}


@api_router.post("/groups/{group}/reconcile")
@read_only_check
@opsi_server_write_check
def reconcile_group(request: Request, group: str) -> dict:
	require_full_scope()
	require_group(group)
	clients = members(backend, group, "HostGroup")
	with mysql.session() as session:
		enqueue(session, clients)
	return {"queued": len(clients)}


@api_router.get("/clients/{client}")
def get_client_assignments(client: str, effective: bool = False) -> dict:
	require_full_scope()
	require_client(client)
	plan = client_plan(backend, client)
	product_ids = set(plan["products"])
	if effective:
		values = backend.configState_getValues(config_ids=[KIOSK_CONFIG], object_ids=[client], with_defaults=True)
		group_ids = values.get(client, {}).get(KIOSK_CONFIG) or []
		plan["effectiveKiosk"] = [
			{"id": group, "products": members(backend, group, "ProductGroup")} for group in dict.fromkeys(group_ids)
		]
		product_ids.update(product for group in plan["effectiveKiosk"] for product in group["products"])
	plan["productNames"] = {
		product.id: product.name or product.id for product in backend.product_getObjects(id=sorted(product_ids))
	} if product_ids else {}
	with mysql.session() as session:
		row = session.execute(text(f"SELECT checked_at, result FROM {RESULT} WHERE client_id=:client"),
			{"client": client}).mappings().first()
		pending = session.execute(text(f"SELECT 1 FROM {QUEUE} WHERE client_id=:client"), {"client": client}).scalar()
	plan["lastRun"] = {"at": row["checked_at"], "result": json.loads(row["result"])} if row and row["result"] else None
	plan["pending"] = bool(pending)
	return plan


@api_router.post("/clients/{client}/reconcile")
@read_only_check
@opsi_server_write_check
def reconcile_client(request: Request, client: str) -> dict:
	require_full_scope()
	require_client(client)
	with mysql.session() as session:
		enqueue(session, [client])
	return {"queued": 1}
