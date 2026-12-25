import { defineComponent, h } from 'vue';

export const BusinessAgentsIcon = defineComponent({
  name: 'BusinessAgentsIcon',
  setup() {
    return () =>
      h(
        'svg',
        {
          xmlns: 'http://www.w3.org/2000/svg',
          viewBox: '0 0 24 24',
          fill: 'none',
        },
        [
          h('rect', { x: '4', y: '8', width: '16', height: '12', rx: '2', stroke: 'currentColor', 'stroke-width': '1.6' }),
          h('path', { d: 'M12 8V5.5M9.5 5.5h5', stroke: 'currentColor', 'stroke-width': '1.6', 'stroke-linecap': 'round' }),
          h('circle', { cx: '9', cy: '13.5', r: '1.1', fill: 'currentColor' }),
          h('circle', { cx: '15', cy: '13.5', r: '1.1', fill: 'currentColor' }),
          h('path', { d: 'M9 17h6', stroke: 'currentColor', 'stroke-width': '1.6', 'stroke-linecap': 'round' }),
        ],
      );
  },
});
