<script setup>
import { state } from "../store";
</script>

<template>
  <div id="toast" class="toast" :class="{ on: !!state.toast }">{{ state.toast }}</div>
</template>
