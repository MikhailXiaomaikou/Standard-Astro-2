import type { Lang } from "./index";

// Application shell, route-level failure and landing-page copy.
export const shellTranslations: Record<string, Record<Lang, string>> = {
  "error.unexpected_response": {
    en: "The server answered {endpoint} with an unexpected format. The backend may be a different version than this page.",
    zh: "服务器对 {endpoint} 的响应格式不符合预期，后端版本可能与当前页面不一致。",
    fr: "Le serveur a répondu à {endpoint} dans un format inattendu. Le backend n’a peut-être pas la même version que cette page.",
    es: "El servidor respondió a {endpoint} con un formato inesperado. Es posible que el backend tenga otra versión que esta página.",
  },
  "crash.title": {
    en: "This page stopped unexpectedly",
    zh: "页面意外中断",
    fr: "Cette page s’est arrêtée de façon inattendue",
    es: "Esta página se detuvo inesperadamente",
  },
  "crash.body": {
    en: "Your saved research is not affected. Try loading the page again, or continue elsewhere — navigation still works.",
    zh: "已保存的研究不受影响。可以重新加载本页，或通过导航前往其他页面。",
    fr: "Vos recherches enregistrées ne sont pas affectées. Rechargez la page ou continuez ailleurs : la navigation fonctionne toujours.",
    es: "Su investigación guardada no se ve afectada. Vuelva a cargar la página o continúe en otra sección: la navegación sigue funcionando.",
  },
  "crash.retry": { en: "Try again", zh: "重试", fr: "Réessayer", es: "Reintentar" },
  "crash.home": { en: "Go to home", zh: "返回首页", fr: "Aller à l’accueil", es: "Ir al inicio" },
  "crash.details": { en: "Technical details", zh: "技术细节", fr: "Détails techniques", es: "Detalles técnicos" },
};
