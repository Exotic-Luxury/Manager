import type { PageResult } from '#shared/types/manager'

export function useManagerTable<T>(key: string, load: (options: { page: number, pageSize: number, term: string, signal: AbortSignal }) => Promise<PageResult<T>>) {
  const page = ref(1)
  const pageSize = 25
  const search = ref('')
  const term = ref('')
  const requestKey = computed(() => `${key}:${page.value}:${term.value}`)
  const request = useAsyncData(requestKey, (_app, { signal }) => load({ page: page.value, pageSize, term: term.value, signal }), {
    lazy: true,
    getCachedData: () => undefined
  })

  function submitSearch() {
    page.value = 1
    term.value = search.value.trim()
  }

  return { ...request, page, pageSize, search, term, submitSearch }
}
