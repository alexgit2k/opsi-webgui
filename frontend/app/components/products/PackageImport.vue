<!--
  This file is part of the OPSI-WebGUI application.
  Copyright (c) UIB GmbH info@uib.de 2026
  License: AGPL-3.0
-->
<template>
  <CoreAppButton size="sm" variant="outline" color="primary" :icon="icons.upload" @click="openDialog">
    {{ $t('products.packageImport.title') }}
  </CoreAppButton>

  <CoreAppModal v-model:open="open" :title="$t('products.packageImport.title')" :dismissible="!installing" :close="!installing">
    <template #body>
      <form class="space-y-4" @submit.prevent="install">
        <p v-if="success" role="status">{{ $t('products.packageImport.success', { depot: depotId }) }}</p>
        <template v-else>
          <label :for="fileInputId" class="block space-y-1">
            <span class="text-sm font-medium">{{ $t('products.packageImport.file') }}</span>
            <input
              :id="fileInputId"
              type="file"
              accept=".opsi"
              class="package-file-input block w-full rounded-md border border-(--color-border) p-2 text-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-(--color-primary) disabled:opacity-50"
              :disabled="installing"
              required
              @change="selectFile"
            />
          </label>
          <label :for="depotInputId" class="block space-y-1">
            <span class="text-sm font-medium">{{ $t('products.packageImport.depot') }}</span>
            <select
              :id="depotInputId"
              v-model="depotId"
              class="block w-full rounded-md border border-(--color-border) bg-(--color-surface) p-2 text-sm"
              :disabled="loadingDepots || installing || depots.length === 0"
              required
            >
              <option value="" disabled>{{ $t('products.packageImport.selectDepot') }}</option>
              <option v-for="depot in depots" :key="depot" :value="depot">{{ depot }}</option>
            </select>
          </label>
          <p v-if="loadingDepots" role="status">{{ $t('products.packageImport.loadingDepots') }}</p>
          <p v-else-if="!error && depots.length === 0">{{ $t('products.packageImport.noDepots') }}</p>
          <p v-if="installing" role="status">{{ $t('products.packageImport.installing') }}</p>
        </template>

        <CoreAppAlertInline v-if="error" color="error" :title="error" />
        <div class="flex justify-end gap-2">
          <CoreAppButton v-if="success" type="button" @click="open = false">{{ $t('common.close') }}</CoreAppButton>
          <CoreAppButton v-else type="submit" color="primary" :disabled="!file || !depotId || installing" :loading="installing">
            {{ $t('products.packageImport.install') }}
          </CoreAppButton>
        </div>
      </form>
    </template>
  </CoreAppModal>
</template>

<script setup lang="ts">
  import { formatApiErrorMessage } from '~/composables/useApiHelpers'

  const emit = defineEmits<{ installed: [] }>()
  const { t } = useI18n()
  const icons = useIcons()
  const { getServerIds, importProductPackage } = useApiHelpers()
  const fileInputId = useId()
  const depotInputId = useId()
  const open = ref(false)
  const depots = ref<string[]>([])
  const depotId = ref('')
  const file = shallowRef<File>()
  const loadingDepots = ref(false)
  const installing = ref(false)
  const success = ref(false)
  const error = ref('')

  async function openDialog() {
    if (loadingDepots.value || installing.value) return
    depots.value = []
    depotId.value = ''
    file.value = undefined
    success.value = false
    error.value = ''
    loadingDepots.value = true
    open.value = true
    try {
      const result = await getServerIds()
      depots.value = result.data ?? []
      if (depots.value.length === 1) depotId.value = depots.value[0] ?? ''
      error.value = result.error?.message ?? ''
    } finally {
      loadingDepots.value = false
    }
  }

  function selectFile(event: Event) {
    const selected = (event.target as HTMLInputElement).files?.[0]
    const valid = selected && selected.size > 0 && selected.name.toLowerCase().endsWith('.opsi')
    file.value = valid ? selected : undefined
    error.value = valid || !selected ? '' : t('products.packageImport.invalidFile')
  }

  async function install() {
    if (installing.value || !file.value || !depotId.value) return
    installing.value = true
    error.value = ''
    try {
      await importProductPackage(depotId.value, file.value)
      success.value = true
      emit('installed')
    } catch (cause) {
      error.value = formatApiErrorMessage(cause)
    } finally {
      installing.value = false
    }
  }
</script>

<style scoped>
  .package-file-input::file-selector-button {
    margin-inline-end: 0.75rem;
    padding: 0.375rem 0.75rem;
    border: 1px solid var(--color-primary);
    border-radius: 0.375rem;
    background-color: transparent;
    color: var(--color-primary-soft-text);
    font-weight: 500;
    cursor: pointer;
  }

  .package-file-input:not(:disabled)::file-selector-button:hover {
    background-color: var(--color-primary-soft-bg);
  }

  .package-file-input:disabled::file-selector-button {
    cursor: not-allowed;
  }
</style>
