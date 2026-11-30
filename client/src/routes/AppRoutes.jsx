import { SalesPage } from "../modules/admin/SalesPage";
import { QuickReceivePage } from "../modules/receiving/QuickReceivePage";
import { LedgerPage, ExpensesPage } from "../modules/admin/LedgerPage";
import { AccountingReportsPage } from "../modules/admin/AccountingReportsPage";
import { ProductLookupPage } from "../modules/products/ProductLookupPage";
import { PublicHome } from "../modules/platform/PublicSite";
import { PUBLIC_PATHS } from "../seo/publicPages";
import { PublicReceiptPage } from "../modules/receipts/PublicReceiptPage";
import { RegisterPage, OnboardingPage, SelectBusinessPage, ForgotPasswordPage, ResetPasswordPage } from "../modules/platform/Onboarding";
import { SubscriptionPage } from "../modules/billing/SubscriptionPage";
import { MoneyLentPage } from "../modules/loans/MoneyLentPage";
import { InvestmentsPage } from "../modules/investments/InvestmentsPage";
import { ProtectedPages } from "../core/auth/ProtectedPages";
import { MoneyCheckPage } from "../modules/accounting/MoneyCheckPage";
import { StockCheckPage } from "../modules/inventory/StockCheckPage";
import { PlatformAdminPage } from "../modules/billing/PlatformAdminPage";
import { AssistantAdminPage } from "../modules/billing/AssistantAdminPage";
import { SettingsPage } from "../modules/settings/SettingsPage";
import { ReceiptHistoryPage } from "../modules/inventory/ReceiptHistoryPage";
import { StockAdjustmentPage } from "../modules/inventory/StockAdjustmentPage";
import { Navigate, Route, Routes } from "react-router-dom";
import { StaffLayout } from "../layouts/StaffLayout";
import { LoginPage } from "../modules/auth/AuthPages";
import {
  AnalyticsPage,
  DashboardPage,
  PosPage,
} from "../modules/admin/AdminPages";
import { DigitalShopPage } from "../modules/digital-shop/DigitalShopPage";
import { CategoriesPage } from "../modules/digital-shop/CategoriesPage";
import { BrandsPage } from "../modules/products/BrandsPage";
import { ProductsPage } from "../modules/products/ProductsPage";
import { BarcodeLabelsPage } from "../modules/products/BarcodeLabelsPage";
import { ReceivePage } from "../modules/receiving/ReceivePage";
import { StaffProtectedRoute } from "./ProtectedRoutes";
import { CyberDashboardPage } from "../modules/cyber/CyberDashboardPage";
import { CyberIncomePage, CyberServiceIncomePage } from "../modules/cyber/CyberIncomePage";
import { WorkersPage } from "../modules/cyber/WorkersPage";
import { MpesaDashboardPage } from "../modules/mpesa/MpesaDashboardPage";
import { MpesaCommissionPage } from "../modules/mpesa/MpesaCommissionPage";
import { MkopaPage } from "../modules/mkopa/MkopaPage";
import { ToBuyPage } from "../modules/tobuy/ToBuyPage";
import { PromisesPage } from "../modules/promises/PromisesPage";
import { ChamaDetailPage, ChamaHomePage, ChamaSetupPage } from "../modules/chama/ChamaPages";
import { FrontDeskPage, GuestsPage } from "../modules/hotel/FrontDeskPage";
import { StayPage } from "../modules/hotel/StayPage";
import { RoomsSetupPage } from "../modules/hotel/RoomsSetupPage";
import { KitchenPage, MenuPage } from "../modules/hotel/MenuKitchenPages";
export function AppRoutes() {
  return (
    <Routes>
      {PUBLIC_PATHS.map(path => <Route key={path} path={path} element={<PublicHome />} />)}
      <Route path="/register" element={<RegisterPage />} />
      <Route path="/onboarding" element={<OnboardingPage />} />
      <Route path="/select-business" element={<SelectBusinessPage />} />
      <Route path="/reset-password" element={<ResetPasswordPage />} />
      <Route path="/forgot-password" element={<ForgotPasswordPage />} />
      <Route path="/password-reset" element={<ForgotPasswordPage />} />
      <Route path="/login" element={<LoginPage />} />
      <Route path="/r/:token" element={<PublicReceiptPage />} />
      <Route
        path="/admin"
        element={
          <StaffProtectedRoute>
            <StaffLayout />
          </StaffProtectedRoute>
        }
      >
        <Route index element={<Navigate to="/admin/dashboard" replace />} />
        <Route path="subscription" element={<SubscriptionPage />} />
        <Route path="money-lent" element={<MoneyLentPage />} />
        <Route path="mkopa" element={<MkopaPage />} />
        <Route path="to-buy" element={<ToBuyPage />} />
        <Route path="promises" element={<PromisesPage />} />
        <Route element={<ProtectedPages />}>
          <Route path="investments" element={<InvestmentsPage />} />
          <Route path="mpesa" element={<MpesaDashboardPage />} />
          <Route path="mpesa/transactions" element={<MpesaDashboardPage />} />
          <Route path="mpesa/reconciliation" element={<MpesaDashboardPage />} />
          <Route path="mpesa/commission" element={<MpesaCommissionPage />} />
        </Route>
        <Route path="money-check" element={<MoneyCheckPage />} />
        <Route path="stock-check" element={<StockCheckPage />} />
        <Route path="platform" element={<PlatformAdminPage />} />
        <Route path="platform/assistants" element={<AssistantAdminPage />} />
        <Route path="dashboard" element={<DashboardPage />} />
        <Route path="product-lookup" element={<ProductLookupPage />} />
        <Route path="products" element={<ProductsPage />} />
        <Route path="products/barcodes" element={<BarcodeLabelsPage />} />
        <Route path="pos" element={<PosPage />} />
        <Route path="rooms" element={<FrontDeskPage />} />
        <Route path="rooms/guests" element={<GuestsPage />} />
        <Route path="rooms/setup" element={<RoomsSetupPage />} />
        <Route path="rooms/stays/:id" element={<StayPage />} />
        <Route path="menu" element={<MenuPage />} />
        <Route path="kitchen" element={<KitchenPage />} />
        <Route path="quick-receive" element={<QuickReceivePage key="purchase" />} />
        <Route path="opening-stock" element={<QuickReceivePage key="opening" defaultSource="OPENING" />} />
        <Route path="receive" element={<ReceivePage />} />
        <Route path="receipts" element={<ReceiptHistoryPage />} />
        <Route path="receipts/:id" element={<ReceiptHistoryPage />} />
        <Route path="adjust-stock" element={<StockAdjustmentPage />} />
        <Route path="shelf-management" element={<DigitalShopPage />} />
        <Route path="categories" element={<CategoriesPage />} />
        <Route path="brands" element={<BrandsPage />} />
        <Route path="analytics" element={<AnalyticsPage />} />
        <Route path="reports" element={<AccountingReportsPage />} />
        <Route path="reports/journals" element={<LedgerPage />} />
        <Route path="expenses" element={<ExpensesPage />} />
        <Route path="sales-history" element={<SalesPage />} />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="cyber" element={<CyberDashboardPage />} />
        <Route path="cyber/jobs" element={<CyberDashboardPage />} />
        <Route path="cyber/services" element={<CyberDashboardPage />} />
        <Route path="cyber/income" element={<CyberIncomePage />} />
        <Route path="cyber/income/:serviceId" element={<CyberServiceIncomePage />} />
        <Route path="cyber/workers" element={<WorkersPage />} />
        <Route path="chama" element={<ChamaHomePage />} />
        <Route path="chama/setup" element={<ChamaSetupPage />} />
        <Route path="chama/:id" element={<ChamaDetailPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
