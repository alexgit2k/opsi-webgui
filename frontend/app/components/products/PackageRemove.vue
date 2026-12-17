<!--
  This file is part of the OPSI-WebGUI application.
  Copyright (c) UIB GmbH info@uib.de 2026
  License: AGPL-3.0
-->
<template>
  <CoreAppModal
    :open="true"
    :title="t('products.packageRemove.title')"
    :dismissible="!removing"
    :close="!removing"
    @update:open="!$event && !removing && emit('close')"
  >
    <template #body>
      <form class="space-y-4" @submit.prevent="remove">
        <p class="text-sm font-medium">{{ productLabel(product.productId, product.name) }}</p>
        <label :for="depotInputId" class="block space-y-1">
          <span class="text-sm font-medium">{{ t('products.packageRemove.depot') }}</span>
          <select
            :id="depotInputId"
            v-model="depotId"
            class="block w-full rounded-md border border-(--color-border) bg-(--color-surface) p-2 text-sm"
            :disabled="removing"
            required
          >
            <option value="" disabled>{{ t('products.packageRemove.selectDepot') }}</option>
            <option v-for="depot in depots" :key="depot" :value="depot">{{ depot }}</option>
          </select>
        </label>
        <p v-if="depotId" class="text-sm">{{ t('products.packageRemove.confirm', { product: product.productId, depot: depotId }) }}</p>
        <CoreAppAlertInline v-if="error" color="error" :title="error" />
        <div class="flex justify-end gap-2">
          <CoreAppButton type="button" variant="outline" :disabled="removing" @click="emit('close')">
            {{ t('common.cancel') }}
          </CoreAppButton>
          <CoreAppButton type="submit" color="error" :loading="removing" :disabled="!depotId || removing">
            {{ t('products.packageRemove.remove') }}
          </CoreAppButton>
        </div>
      </form>
    </template>
  </CoreAppModal>
</template>

<script setup lang="ts">
  import { formatApiErrorMessage } from '~/composables/useApiHelpers'
  import type { ProductRow } from '~/types'

  const props = defineProps<{ product: ProductRow }>()
  const emit = defineEmits<{ close: []; removed: [depot: string] }>()
  const { t } = useI18n()
  const { removeProductPackage } = useApiHelpers()
  const { productLabel } = useCachedData()
  const depotInputId = useId()
  const depots = [...new Set(props.product.selectedDepots)].sort()
  const depotId = ref(depots.length === 1 ? depots[0] ?? '' : '')
  const removing = ref(false)
  const error = ref('')

  async function remove() {
    if (!depotId.value || removing.value) return
    const targetDepot = depotId.value
    removing.value = true
    error.value = ''
    try {
      await removeProductPackage(props.product.productId, targetDepot)
      emit('removed', targetDepot)
    } catch (cause) {
      error.value = formatApiErrorMessage(cause)
    } finally {
      removing.value = false
    }
  }
</script>
