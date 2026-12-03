/*
 * مدخل تشغيل واجهة React: يجهز نقطة العرض ويحمّل التطبيق الرئيسي وملف التنسيقات.
 * StrictMode يساعد أثناء التطوير على كشف بعض أنماط الاستخدام غير الآمنة للـHooks.
 */
import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import "@fontsource/ibm-plex-sans-arabic/400.css";
import "@fontsource/ibm-plex-sans-arabic/500.css";
import "@fontsource/ibm-plex-sans-arabic/600.css";
import "./styles.css";
import "./theme.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode><App /></React.StrictMode>,
);
