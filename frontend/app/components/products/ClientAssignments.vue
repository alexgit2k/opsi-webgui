<template>
  <div class="flex min-h-0 flex-1 flex-col">
    <CoreAppAlertInline v-if="error" color="error" :title="$t('common.error')" :description="error" />
    <CoreAppDataTable
      v-else
      table-id="product-client-assignments"
      row-key="clientId"
      :rows="visibleAssignments"
      :columns="columns"
      :loading="loading"
      :selectable="false"
      :filterable="false"
      :show-refresh="false"
      @row-activate="openClient"
    >
      <template #cell-clientId="{ row }">
        <NuxtLink :to="clientProductsRoute(row.clientId)" class="hover:underline focus-visible:underline" @click.stop>
          {{ row.clientId }}
        </NuxtLink>
      </template>
      <template #cell-installationStatus="{ row }">
        <ProductsInstallationStatusBadge :status="row.installationStatus" icon-only />
      </template>
      <template #cell-actionResult="{ row }">
        <ProductsActionResultBadge :result="row.actionResult" icon-only />
      </template>
    </CoreAppDataTable>
  </div>
</template>

<script setup lang="ts">
  import type { DataTableColumnDef } from '~/composables/data-table/useDataTableSettings'
  import type { ProductType } from '~/types'

  interface Assignment {
    clientId: string
    installationStatus: string
    actionResult: string
  }

  const props = defineProps<{ productId: string; productType: ProductType; filterQuery: string }>()
  const { apiGet } = useApiHelpers()
  const assignments = ref<Assignment[]>([])
  const loading = ref(false)
  const error = ref('')
  const visibleAssignments = computed(() => {
    const query = props.filterQuery.trim().toLowerCase()
    return assignments.value.filter(({ clientId }) => clientId.toLowerCase().includes(query))
  })

  const { t } = useI18n()
  const icons = useIcons()
  const columns = computed<DataTableColumnDef[]>(() => [
    { key: 'clientId', label: t('clients.title'), alwaysVisible: true },
    {
      key: 'installationStatus',
      label: t('products.status'),
      headerIcon: icons.productInstallationStatusInstalled,
      align: 'center',
      class: 'text-center w-16',
    },
    {
      key: 'actionResult',
      label: t('common.result'),
      headerIcon: icons.productActionResult,
      align: 'center',
      class: 'text-center w-16',
    },
  ])

  function clientProductsRoute(clientId: string) {
    return {
      path: '/clients',
      query: {
        client: clientId,
        view: 'panel',
        panelType: 'products',
        sortBy: 'installationStatus',
        type: props.productType === 'NetbootProduct' ? 'netboot' : 'localboot',
        sortDirection: 'desc',
      },
    }
  }

  function openClient(row: Assignment) {
    return navigateTo(clientProductsRoute(row.clientId))
  }

  watch(
    () => [props.productId, props.productType] as const,
    async ([productId, type], _previous, onCleanup) => {
      const controller = new AbortController()
      onCleanup(() => controller.abort())
      assignments.value = []
      loading.value = true
      error.value = ''
      const result = await apiGet<Assignment[]>(
        `/opsidata/products/${encodeURIComponent(productId)}/assignments`,
        { type },
        { signal: controller.signal },
      )
      if (controller.signal.aborted) return
      assignments.value = result.data ?? []
      error.value = result.error?.message ?? ''
      loading.value = false
    },
    { immediate: true },
  )
</script>
