export default defineNuxtConfig({
  compatibilityDate: '2026-12-18',
  ssr: false,
  app: {
    baseURL: '/app/',
    head: {
      title: 'ManagerWeb',
      htmlAttrs: { lang: 'es' },
      meta: [{ name: 'description', content: 'Espacio de trabajo contable' }]
    }
  },
  modules: ['@nuxt/ui', '@pinia/nuxt'],
  css: ['~/assets/css/main.css'],
  ui: { fonts: false },
  icon: {
    provider: 'none',
    clientBundle: {
      scan: true,
      icons: [
        'lucide:truck',
        'lucide:list-tree',
        'lucide:circle-check',
        'lucide:trash',
        'lucide:percent',
        'lucide:wallet',
        'lucide:arrow-left-right',
        'lucide:landmark',
        'lucide:chart-column',
        'lucide:folder-tree',
        'lucide:network'
      ]
    }
  },
  devtools: { enabled: false }
})
