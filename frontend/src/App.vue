<template>
  <div class="app-shell">
    <aside class="app-side">
      <h1 class="app-title">农田托管调度台</h1>
      <nav class="nav-list">
        <RouterLink v-for="item in navItems" :key="item.path" :to="item.path" class="nav-item">
          {{ item.label }}
        </RouterLink>
      </nav>
    </aside>
    <main class="app-main">
      <header class="app-head">
        <span class="head-desc">农技员编排托管田块、分配农机与作业时序，各方签收农事后按统一作业计划执行。</span>
      </header>
      <RouterView :key="$route.path" />
    </main>
  </div>
</template>

<script setup lang="ts">
import { MODULES } from '@/data/modules'

const navItems = [
  { label: '运营概览', path: '/' },
  ...MODULES.map((item) => ({ label: item.name, path: `/${item.key}` })),
]
</script>
