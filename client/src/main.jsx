import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import { AuthProvider } from "./core/auth/AuthContext";
import "./index.css";
import { applyTheme } from "./core/ui/theme";
import { preventPinchZoom } from "./core/ui/pinchZoom";
import { centerNewForms } from "./core/ui/centerForms";
import { tabTitle } from "./seo/publicPages";
import { dismissSplashWhenReady } from "./core/ui/splash";
applyTheme();
// Opening on the dashboard (the installed app always does), its code starts downloading now, alongside the sign-in check,
// instead of after it.
if (window.location.pathname === "/admin/dashboard") import("./modules/admin/DashboardPage").catch(() => {});
preventPinchZoom();
centerNewForms();
// The HTML's long title is for search engines; people see just "DukaFlow" in the tab, on every page.
document.title = tabTitle({ title: document.title });
ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <BrowserRouter>
      <AuthProvider>
        <App />
      </AuthProvider>
    </BrowserRouter>
  </React.StrictMode>,
);
// The opening screen leaves once the first page is drawn and has finished loading.
dismissSplashWhenReady();
