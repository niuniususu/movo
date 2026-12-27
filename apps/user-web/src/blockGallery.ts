/**
 * 标准块陈列墙独立入口（不依赖 naive-ui / router / 登录 / API）。
 * 构建产物：dist/block-gallery.html，可被 admin-web 以 iframe 方式嵌入。
 */
import { createApp } from 'vue'
import BlockGallery from './components/blocks/BlockGallery.vue'

const mountPoint = document.getElementById('block-gallery-app')
if (mountPoint) {
  createApp(BlockGallery).mount(mountPoint)
} else {
  console.warn('[block-gallery] 未找到挂载点 #block-gallery-app')
}
