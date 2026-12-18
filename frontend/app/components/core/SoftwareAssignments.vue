<template>
  <section class="space-y-3 p-2 text-sm" :class="{ 'rounded border border-(--color-border)': !group }" :aria-label="$t('softwareAssignments.title')">
    <p v-if="error" role="alert" class="text-red-600">{{ error }}</p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <p v-if="loading">{{ $t('softwareAssignments.loading') }}</p>
    <template v-else-if="group">
      <fieldset v-for="delivery in deliveryTypes" :key="delivery" class="space-y-1" :disabled="readOnly || busy">
        <legend class="font-medium">{{ $t(`softwareAssignments.${delivery}`) }}</legend>
        <div class="flex flex-wrap gap-1">
          <button
            v-for="entry in rules.filter((item) => item.delivery === delivery)"
            :key="`${entry.target_type}:${entry.target_id}`"
            class="rounded border border-(--color-border) px-2 py-0.5"
            type="button"
            :aria-label="`${$t('common.remove')} ${selectedLabel(entry)}`"
            @click="remove(entry)"
          >
            {{ $t(`softwareAssignments.${entry.target_type}`) }} · {{ selectedLabel(entry) }} ×
          </button>
        </div>
        <UPopover v-if="!readOnly" :ui="{ content: 'p-0 w-96 max-w-[90vw]' }">
          <CoreAppButton size="xs" variant="outline" :disabled="busy" :icon="icons.add"
            :aria-label="`${$t('common.add')} · ${$t(`softwareAssignments.${delivery}`)}`">
            {{ $t('common.add') }}
          </CoreAppButton>
          <template #content>
            <div class="max-h-72 overflow-y-auto">
              <div class="sticky top-0 z-10 border-b border-(--color-border) bg-(--color-surface-elevated) p-2">
                <CoreAppInput v-model="search[delivery]" size="xs" class="w-full"
                  :aria-label="$t('common.filter')" :placeholder="$t('groups.membersSearch')" />
              </div>
              <div v-for="groupOption in visibleGroups(delivery)" :key="groupOption.id" class="px-2 py-1">
                <div class="flex items-center gap-1">
                  <CoreAppButton size="xs" variant="ghost" color="neutral"
                    :icon="isExpanded(delivery, groupOption.id) ? icons.chevronDown : icons.chevronRight"
                    :aria-label="groupOption.label" :aria-expanded="isExpanded(delivery, groupOption.id)"
                    @click="toggleExpanded(delivery, groupOption.id)" />
                  <label class="flex min-w-0 flex-1 items-center gap-2">
                    <CoreAppCheckbox :model-value="isSelected(delivery, 'product_group', groupOption.id)" :disabled="busy"
                      @update:model-value="toggleSelection(delivery, 'product_group', groupOption.id)" />
                    <span>{{ choiceLabel('product_group', groupOption) }}</span>
                  </label>
                </div>
                <template v-if="isExpanded(delivery, groupOption.id)">
                  <label v-for="product in groupOption.products" :key="product.id" class="flex items-center gap-2 py-1 pl-9 pr-2">
                    <CoreAppCheckbox :model-value="isSelected(delivery, 'product', product.id)" :disabled="busy"
                      @update:model-value="toggleSelection(delivery, 'product', product.id)" />
                    <span>{{ choiceLabel('product', product) }}</span>
                  </label>
                </template>
              </div>
              <label v-for="product in standaloneProducts(delivery)" :key="product.id" class="flex items-center gap-2 px-2 py-1 pl-7">
                <CoreAppCheckbox :model-value="isSelected(delivery, 'product', product.id)" :disabled="busy"
                  @update:model-value="toggleSelection(delivery, 'product', product.id)" />
                <span>{{ choiceLabel('product', product) }}</span>
              </label>
              <p v-if="!visibleGroups(delivery).length && !standaloneProducts(delivery).length" class="p-2 text-(--color-text-muted)">
                {{ $t('common.noResults') }}
              </p>
            </div>
          </template>
        </UPopover>
      </fieldset>
      <div v-if="!readOnly" class="flex flex-wrap gap-2">
        <CoreAppButton size="sm" :disabled="busy || !dirty" @click="previewRules">{{ $t('common.save') }}</CoreAppButton>
        <CoreAppButton size="sm" variant="outline" :disabled="busy || dirty" @click="reconcile">{{ $t('softwareAssignments.reconcile') }}</CoreAppButton>
      </div>
      <div v-if="preview" class="space-y-2 border-t border-(--color-border) pt-2">
        <h3 class="font-medium">{{ $t('softwareAssignments.preview', { count: preview.clients.length }) }}</h3>
        <ul class="max-h-48 space-y-1 overflow-auto">
          <li v-for="item in preview.clients" :key="item.client">
            <strong>{{ item.client }}</strong>
            <div v-if="item.setup.length">Setup · {{ item.setup.join(', ') }}</div>
            <div v-if="item.kioskAdded.length">Kiosk + {{ item.kioskAdded.join(', ') }}</div>
            <div v-if="item.kioskRemoved.length">Kiosk − {{ item.kioskRemoved.join(', ') }}</div>
            <div v-if="item.kioskGroupsAdded.length">{{ $t('softwareAssignments.kioskGroupsAdded', { groups: item.kioskGroupsAdded.join(', ') }) }}</div>
            <div v-if="item.kioskGroupsRemoved.length">{{ $t('softwareAssignments.kioskGroupsRemoved', { groups: item.kioskGroupsRemoved.join(', ') }) }}</div>
            <div v-if="item.kioskAutomatic.length">{{ $t('softwareAssignments.kioskAutomatic', { products: item.kioskAutomatic.join(', ') }) }}</div>
            <div v-if="item.emptyGroups.length || item.missingDepot.length || item.missingKioskConfig || item.openRequests.some((entry) => entry.blocksSetup)" class="text-red-600">
              <strong>{{ $t('softwareAssignments.obstacles') }}</strong>
              <p v-if="item.emptyGroups.length">{{ $t('softwareAssignments.emptyGroups', { groups: item.emptyGroups.join(', ') }) }}</p>
              <p v-if="item.missingDepot.length">{{ $t('softwareAssignments.missingDepot', { depot: item.depot, products: item.missingDepot.join(', ') }) }}</p>
              <p v-if="item.missingKioskConfig">{{ $t('softwareAssignments.missingKioskConfig') }}</p>
              <p v-for="entry in item.openRequests.filter((request) => request.blocksSetup)" :key="entry.product">
                {{ $t('softwareAssignments.blockedSetup', { product: entry.product, action: entry.action }) }}
              </p>
            </div>
            <div v-if="item.openRequests.length">
              {{ $t('softwareAssignments.openRequests') }} · {{ item.openRequests.map(({ product, action }) => `${product} (${action})`).join(', ') }}
            </div>
            <div v-if="!item.setup.length && !item.kioskAdded.length && !item.kioskRemoved.length
              && !item.kioskGroupsAdded.length && !item.kioskGroupsRemoved.length && !item.kioskAutomatic.length
              && !item.emptyGroups.length && !item.missingDepot.length && !item.missingKioskConfig && !item.openRequests.length">
              {{ $t('softwareAssignments.noChanges') }}
            </div>
          </li>
        </ul>
        <div class="flex gap-2">
          <CoreAppButton size="sm" :disabled="busy" @click="applyRules">{{ $t('softwareAssignments.confirm') }}</CoreAppButton>
          <CoreAppButton size="sm" variant="outline" :disabled="busy" @click="preview = null">{{ $t('common.cancel') }}</CoreAppButton>
        </div>
      </div>
    </template>
    <template v-else-if="clientData">
      <div v-if="effective" class="space-y-1">
        <h3 class="font-medium">{{ $t('softwareAssignments.kiosk') }}</h3>
        <p class="text-xs text-(--color-text-muted)">software-on-demand.product-group-ids</p>
        <p v-if="!clientData.effectiveKiosk?.length" class="text-(--color-text-muted)">{{ $t('common.none') }}</p>
        <details v-for="groupOption in clientData.effectiveKiosk" :key="groupOption.id">
          <summary class="cursor-pointer">{{ assignmentLabel('product_group', groupOption.id) }}</summary>
          <ul class="pl-4">
            <li v-for="product in groupOption.products" :key="product">{{ assignmentLabel('product', product) }}</li>
          </ul>
        </details>
      </div>
      <h3 v-if="effective" class="font-medium">{{ $t('softwareAssignments.effectiveAutomatic') }}</h3>
      <p v-if="effective && !clientData.rules.some((rule) => rule.delivery === 'automatic')" class="text-(--color-text-muted)">
        {{ $t('common.none') }}
      </p>
      <div v-for="delivery in effective ? ['automatic'] as const : deliveryTypes" :key="delivery" class="space-y-1">
        <h3 v-if="!effective" class="font-medium">{{ $t(`softwareAssignments.${delivery}`) }}</h3>
        <details v-for="item in clientData.rules.filter((rule) => rule.delivery === delivery)"
          :key="`${item.group}:${item.type}:${item.id}`" :open="item.type === 'product'">
          <summary class="cursor-pointer">
            {{ effective ? assignmentLabel(item.type, item.id) : item.id }} · <NuxtLink class="underline" :to="{ path: '/groups', query: { groupTab: 'clients', clientGroup: item.group } }">{{ item.group }}</NuxtLink>
          </summary>
          <ul class="space-y-1 pl-4">
            <li v-for="product in item.products" :key="product">
              {{ effective ? assignmentLabel('product', product) : product }} ·
              <template v-if="!effective">
                {{ clientData.products[product]?.installationStatus || '—' }} ·
                {{ clientData.products[product]?.actionRequest || '—' }} ·
              </template>
              {{ clientData.sources[delivery][product]?.join(', ') }}
            </li>
          </ul>
        </details>
      </div>
      <p v-if="!effective && clientData.pending" role="status">{{ $t('softwareAssignments.pending') }}</p>
      <div v-if="!effective && clientData.lastRun">
        {{ $t('softwareAssignments.lastRun') }} · {{ new Date(clientData.lastRun.at).toLocaleString() }}
        <p v-if="clientData.lastRun.result.setup?.length">Setup · {{ clientData.lastRun.result.setup.join(', ') }}</p>
        <ul v-if="clientData.lastRun.result.errors" class="text-red-600">
          <li v-for="(message, product) in clientData.lastRun.result.errors" :key="product">{{ product }} · {{ message }}</li>
        </ul>
      </div>
      <CoreAppButton v-if="!effective && !readOnly" size="sm" :disabled="busy" @click="reconcile">{{ $t('softwareAssignments.reconcile') }}</CoreAppButton>
    </template>
  </section>
</template>

<script setup lang="ts">
  import { formatApiErrorMessage } from '~/composables/useApiHelpers'

  const props = defineProps<{ group?: string; client?: string; readOnly: boolean; effective?: boolean }>()
  const { $customFetch } = useNuxtApp() as unknown as { $customFetch: typeof $fetch }
  const { t } = useI18n()
  const icons = useIcons()
  const deliveryTypes = ['automatic', 'kiosk'] as const
  type Delivery = (typeof deliveryTypes)[number]
  type Target = 'product' | 'product_group'
  type Rule = { delivery: Delivery; target_type: Target; target_id: string }
  type Preview = {
    confirmation: string
    clients: Array<{
      client: string
      depot: string
      setup: string[]
      kioskAdded: string[]
      kioskRemoved: string[]
      kioskGroupsAdded: string[]
      kioskGroupsRemoved: string[]
      kioskAutomatic: string[]
      emptyGroups: string[]
      missingDepot: string[]
      missingKioskConfig: boolean
      openRequests: Array<{ product: string; action: string; blocksSetup: boolean }>
    }>
  }
  type ClientData = {
    rules: Array<{ group: string; delivery: Delivery; type: Target; id: string; products: string[] }>
    products: Record<string, { installationStatus: string | null; actionRequest: string | null }>
    effectiveKiosk?: Array<{ id: string; products: string[] }>
    productNames?: Record<string, string>
    sources: Record<Delivery, Record<string, string[]>>
    lastRun: { at: string; result: { setup?: string[]; errors?: Record<string, string> } } | null
    pending: boolean
  }
  const rules = ref<Rule[]>([])
  const savedRules = ref('')
  const dirty = computed(() => JSON.stringify(rules.value) !== savedRules.value)
  const search = reactive({ automatic: '', kiosk: '' })
  type Option = { id: string; label: string }
  const catalog = ref<Record<Target, Option[]>>({ product: [], product_group: [] })
  const groupMembers = ref<Record<string, string[]>>({})
  const expanded = reactive<Record<Delivery, Record<string, boolean>>>({ automatic: {}, kiosk: {} })
  const productById = computed(() => new Map(catalog.value.product.map((option) => [option.id, option])))
  const groupedIds = computed(() => new Set(Object.values(groupMembers.value).flat()))
  const clientData = ref<ClientData>()
  const preview = ref<Preview | null>(null)
  const error = ref('')
  const notice = ref('')
  const loading = ref(true)
  const busy = ref(false)
  const url = computed(() => `/opsidata/software-assignments/${props.group ? 'groups' : 'clients'}/${encodeURIComponent(props.group || props.client || '')}`)
  let timer: ReturnType<typeof setTimeout> | undefined
  let disposed = false

  function choiceLabel(type: Target, option: Option): string {
    if (type === 'product') return `${option.label} (${option.id})`
    return option.label.charAt(0).toUpperCase() + option.label.slice(1)
  }

  function selectedLabel(entry: Rule): string {
    const option = entry.target_type === 'product'
      ? productById.value.get(entry.target_id)
      : catalog.value.product_group.find(({ id }) => id === entry.target_id)
    return option ? choiceLabel(entry.target_type, option) : entry.target_id
  }

  function assignmentLabel(type: Target, id: string): string {
    if (type === 'product_group') return choiceLabel(type, { id, label: id })
    const label = clientData.value?.productNames?.[id]
    return label ? choiceLabel(type, { id, label }) : id
  }

  function matches(option: Option, query: string): boolean {
    return `${option.id} ${option.label}`.toLowerCase().includes(query)
  }

  function visibleGroups(delivery: Delivery) {
    const query = search[delivery].trim().toLowerCase()
    return catalog.value.product_group.flatMap((group) => {
      const matchGroup = matches(group, query)
      const products = (groupMembers.value[group.id] ?? [])
        .map((id) => productById.value.get(id))
        .filter((product): product is Option => !!product && (matchGroup || matches(product, query)))
      return matchGroup || products.length ? [{ ...group, products }] : []
    })
  }

  function standaloneProducts(delivery: Delivery) {
    const query = search[delivery].trim().toLowerCase()
    return catalog.value.product.filter((option) => !groupedIds.value.has(option.id) && matches(option, query))
  }

  function isExpanded(delivery: Delivery, group: string): boolean {
    return expanded[delivery][group] ?? Boolean(search[delivery].trim())
  }

  function toggleExpanded(delivery: Delivery, group: string) {
    expanded[delivery][group] = !isExpanded(delivery, group)
  }

  watch(() => search.automatic, () => { expanded.automatic = {} })
  watch(() => search.kiosk, () => { expanded.kiosk = {} })

  function isSelected(delivery: Delivery, type: Target, id: string): boolean {
    return rules.value.some((rule) => rule.delivery === delivery && rule.target_type === type && rule.target_id === id)
  }

  function toggleSelection(delivery: Delivery, type: Target, id: string) {
    const entry = rules.value.find((rule) => rule.delivery === delivery && rule.target_type === type && rule.target_id === id)
    if (entry) remove(entry)
    else rules.value.push({ delivery, target_type: type, target_id: id })
    preview.value = null
  }

  function remove(entry: Rule) {
    rules.value = rules.value.filter((rule) => rule !== entry)
    preview.value = null
  }

  async function load() {
    try {
      if (props.group) {
        const data = await $customFetch<{ rules: Rule[]; catalog: typeof catalog.value; groupMembers: Record<string, string[]> }>(url.value)
        catalog.value = data.catalog
        groupMembers.value = data.groupMembers ?? {}
        rules.value = data.rules.map(({ delivery, target_type, target_id }) => ({ delivery, target_type, target_id }))
        savedRules.value = JSON.stringify(rules.value)
      } else {
        clientData.value = await $customFetch<ClientData>(url.value, { query: props.effective ? { effective: true } : undefined })
        if (clientData.value.pending && !disposed) timer = setTimeout(load, 3000)
      }
    } catch (issue) {
      error.value = formatApiErrorMessage(issue)
    } finally {
      loading.value = false
    }
  }

  async function action(run: () => Promise<void>) {
    error.value = ''
    notice.value = ''
    busy.value = true
    try {
      await run()
    } catch (issue) {
      error.value = formatApiErrorMessage(issue)
    } finally {
      busy.value = false
    }
  }

  function previewRules() {
    return action(async () => {
      preview.value = await $customFetch<Preview>(`${url.value}/rules`, { method: 'POST', body: { rules: rules.value } })
    })
  }

  function applyRules() {
    return action(async () => {
      const confirmation = preview.value?.confirmation
      preview.value = null
      if (!confirmation) return
      const data = await $customFetch<{ queued: number }>(`${url.value}/rules`, {
        method: 'POST', body: { rules: rules.value, confirmation },
      })
      await load()
      notice.value = t('softwareAssignments.queued', { count: data.queued })
    })
  }

  function reconcile() {
    return action(async () => {
      const data = await $customFetch<{ queued: number }>(`${url.value}/reconcile`, { method: 'POST' })
      notice.value = t('softwareAssignments.queued', { count: data.queued })
      if (props.client) {
        clearTimeout(timer)
        await load()
      }
    })
  }

  onMounted(load)
  onBeforeUnmount(() => {
    disposed = true
    clearTimeout(timer)
  })
</script>
