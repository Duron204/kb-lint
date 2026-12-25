<script setup lang="ts">
import { RouterLink, RouterView } from "vue-router";
</script>

<template>
  <div class="app-shell">
    <header class="top-nav">
      <RouterLink class="brand" to="/">KB Lint</RouterLink>
      <nav class="nav-links">
        <RouterLink to="/">新建体检</RouterLink>
        <RouterLink to="/history">历史记录</RouterLink>
      </nav>
    </header>
    <main class="app-main">
      <RouterView />
    </main>
  </div>
</template>
