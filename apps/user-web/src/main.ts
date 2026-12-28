import { createApp } from 'vue'
import App from './App.vue'
import './style.css'
import './styles/windows-dark/index.css'
import './styles/nonWindowsDarkSurfaces.css'
import './styles/theme/tokens.css'
import './styles/theme/card-tokens.css'
import './styles/theme/apply.css'
import { isWindowsPlatform } from './platform/windowsPlatform'
import { applyTheme, resolveInitialTheme } from './theme/registry'

document.documentElement.classList.toggle('platform-windows', isWindowsPlatform(navigator))

const storedThemeMode = localStorage.getItem('askai.theme-mode') || 'system'
const startsDark = storedThemeMode === 'dark'
  || (storedThemeMode === 'system' && window.matchMedia('(prefers-color-scheme: dark)').matches)
document.documentElement.classList.toggle('theme-dark', startsDark)
document.documentElement.style.colorScheme = startsDark ? 'dark' : 'light'

// 主题包：URL ?theme= > localStorage['movo.theme'] > default（仅样式，不改业务）。
applyTheme(resolveInitialTheme())

createApp(App).mount('#app')
