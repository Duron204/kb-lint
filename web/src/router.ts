import { createRouter, createWebHistory } from "vue-router";

import History from "./pages/History.vue";
import NewRun from "./pages/NewRun.vue";
import RunDetail from "./pages/RunDetail.vue";

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: "/", name: "new-run", component: NewRun },
    { path: "/runs/:id", name: "run-detail", component: RunDetail },
    { path: "/history", name: "history", component: History },
  ],
});

export default router;
