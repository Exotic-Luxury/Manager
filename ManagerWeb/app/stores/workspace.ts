import { defineStore } from 'pinia'
import { listBusinesses, ManagerRequestError, managerErrorMessage } from '~/services/manager'
import type { Business } from '#shared/types/manager'

export const useWorkspaceStore = defineStore('workspace', () => {
  const businesses = ref<Business[]>([])
  const status = ref<'idle' | 'loading' | 'ready' | 'unauthenticated' | 'error'>('idle')
  const error = ref('')

  async function refresh() {
    if (status.value === 'loading') return
    status.value = 'loading'
    error.value = ''
    try {
      businesses.value = await listBusinesses()
      status.value = 'ready'
    } catch (cause) {
      businesses.value = []
      error.value = managerErrorMessage(cause)
      status.value = cause instanceof ManagerRequestError && cause.status === 401 ? 'unauthenticated' : 'error'
    }
  }

  return { businesses, status, error, refresh }
})
