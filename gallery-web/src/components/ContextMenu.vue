<script setup>
import { state } from "../store";
</script>

<template>
  <div v-if="state.ctx.open" class="ctxmenu on" :style="{ left: state.ctx.x + 'px', top: state.ctx.y + 'px' }">
    <template v-for="(item, i) in state.ctx.items" :key="i">
      <hr v-if="item === '-'" />
      <button
        v-else
        :class="{ danger: item.danger, disabled: item.disabled }"
        :disabled="item.disabled"
        @click.stop="state.ctx.open = false; item.run && item.run()"
      >{{ item.label }}</button>
    </template>
  </div>
</template>
