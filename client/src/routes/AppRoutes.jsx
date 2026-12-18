import { PublicHome } from "../modules/platform/PublicSite";
import { PUBLIC_PATHS } from "../seo/publicPages";
import { ProtectedPages } from "../core/auth/ProtectedPages";
import { Navigate, Route, Routes } from "react-router-dom";
import { StaffLayout } from "../layouts/StaffLayout";
import { LoginPage } from "../modules/auth/AuthPages";
import { StaffProtectedRoute } from "./ProtectedRoutes";
import { lazy, Suspense } from "react";
import { Loading } from "../components/States";

// Each page is its own download, fetched when it is first opened, so a phone starts with only the code for the page in
// front of it instead of the whole app. The public site, sign-in and the workspace's frame come with the first load.
const page = (load, name) => lazy(() => load().then((module) => ({ default: module[name] })));
const SalesPage = page(() => import("../modules/admin/SalesPage"), "SalesPage");
const QuickReceivePage = page(() => import("../modules/receiving/QuickReceivePage"), "QuickReceivePage");
const LedgerPage = page(() => import("../modules/admin/LedgerPage"), "LedgerPage");
const ExpensesPage = page(() => import("../modules/admin/LedgerPage"), "ExpensesPage");
const AccountingReportsPage = page(() => import("../modules/admin/AccountingReportsPage"), "AccountingReportsPage");
const ProductLookupPage = page(() => import("../modules/products/ProductLookupPage"), "ProductLookupPage");
const PublicReceiptPage = page(() => import("../modules/receipts/PublicReceiptPage"), "PublicReceiptPage");
const RegisterPage = page(() => import("../modules/platform/Onboarding"), "RegisterPage");
const OnboardingPage = page(() => import("../modules/platform/Onboarding"), "OnboardingPage");
const SelectBusinessPage = page(() => import("../modules/platform/Onboarding"), "SelectBusinessPage");
const ForgotPasswordPage = page(() => import("../modules/platform/Onboarding"), "ForgotPasswordPage");
const ResetPasswordPage = page(() => import("../modules/platform/Onboarding"), "ResetPasswordPage");
const SubscriptionPage = page(() => import("../modules/billing/SubscriptionPage"), "SubscriptionPage");
const MoneyLentPage = page(() => import("../modules/loans/MoneyLentPage"), "MoneyLentPage");
const InvestmentsPage = page(() => import("../modules/investments/InvestmentsPage"), "InvestmentsPage");
const MoneyCheckPage = page(() => import("../modules/accounting/MoneyCheckPage"), "MoneyCheckPage");
const StockCheckPage = page(() => import("../modules/inventory/StockCheckPage"), "StockCheckPage");
const PlatformAdminPage = page(() => import("../modules/billing/PlatformAdminPage"), "PlatformAdminPage");
const AssistantAdminPage = page(() => import("../modules/billing/AssistantAdminPage"), "AssistantAdminPage");
const SettingsPage = page(() => import("../modules/settings/SettingsPage"), "SettingsPage");
const ReceiptHistoryPage = page(() => import("../modules/inventory/ReceiptHistoryPage"), "ReceiptHistoryPage");
const StockAdjustmentPage = page(() => import("../modules/inventory/StockAdjustmentPage"), "StockAdjustmentPage");
const AnalyticsPage = page(() => import("../modules/admin/AdminPages"), "AnalyticsPage");
const DashboardPage = page(() => import("../modules/admin/DashboardPage"), "DashboardPage");
const PosPage = page(() => import("../modules/pos/PosPage"), "PosPage");
const DigitalShopPage = page(() => import("../modules/digital-shop/DigitalShopPage"), "DigitalShopPage");
const CategoriesPage = page(() => import("../modules/digital-shop/CategoriesPage"), "CategoriesPage");
const BrandsPage = page(() => import("../modules/products/BrandsPage"), "BrandsPage");
const ProductsPage = page(() => import("../modules/products/ProductsPage"), "ProductsPage");
const BarcodeLabelsPage = page(() => import("../modules/products/BarcodeLabelsPage"), "BarcodeLabelsPage");
const ScanBarcodesPage = page(() => import("../modules/products/ScanBarcodesPage"), "ScanBarcodesPage");
const ScanPage = page(() => import("../modules/scan/ScanPage"), "ScanPage");
const ReceivePage = page(() => import("../modules/receiving/ReceivePage"), "ReceivePage");
const CyberDashboardPage = page(() => import("../modules/cyber/CyberDashboardPage"), "CyberDashboardPage");
const CyberIncomePage = page(() => import("../modules/cyber/CyberIncomePage"), "CyberIncomePage");
const CyberServiceIncomePage = page(() => import("../modules/cyber/CyberIncomePage"), "CyberServiceIncomePage");
const MediaDownloadPage = page(() => import("../modules/cyber/MediaDownloadPage"), "MediaDownloadPage");
const PdfToolsPage = page(() => import("../modules/cyber/PdfToolsPage"), "PdfToolsPage");
const ProtectorsPage = page(() => import("../modules/cyber/ProtectorsPage"), "ProtectorsPage");
const ProtectorPage = page(() => import("../modules/cyber/ProtectorPage"), "ProtectorPage");
const NewProtectorPage = page(() => import("../modules/cyber/ProtectorPage"), "NewProtectorPage");
const FitChangesPage = page(() => import("../modules/cyber/ProtectorPage"), "FitChangesPage");
const ProtectorImportPage = page(() => import("../modules/cyber/ProtectorImportPage"), "ProtectorImportPage");
const WorkersPage = page(() => import("../modules/cyber/WorkersPage"), "WorkersPage");
const MpesaDashboardPage = page(() => import("../modules/mpesa/MpesaDashboardPage"), "MpesaDashboardPage");
const MpesaCommissionPage = page(() => import("../modules/mpesa/MpesaCommissionPage"), "MpesaCommissionPage");
const MkopaPage = page(() => import("../modules/mkopa/MkopaPage"), "MkopaPage");
const ToBuyPage = page(() => import("../modules/tobuy/ToBuyPage"), "ToBuyPage");
const PromisesPage = page(() => import("../modules/promises/PromisesPage"), "PromisesPage");
const ChamaDetailPage = page(() => import("../modules/chama/ChamaPages"), "ChamaDetailPage");
const ChamaHomePage = page(() => import("../modules/chama/ChamaPages"), "ChamaHomePage");
const ChamaSetupPage = page(() => import("../modules/chama/ChamaPages"), "ChamaSetupPage");
const FrontDeskPage = page(() => import("../modules/hotel/FrontDeskPage"), "FrontDeskPage");
const GuestsPage = page(() => import("../modules/hotel/FrontDeskPage"), "GuestsPage");
const StayPage = page(() => import("../modules/hotel/StayPage"), "StayPage");
const RoomsSetupPage = page(() => import("../modules/hotel/RoomsSetupPage"), "RoomsSetupPage");
const KitchenPage = page(() => import("../modules/hotel/MenuKitchenPages"), "KitchenPage");
const MenuPage = page(() => import("../modules/hotel/MenuKitchenPages"), "MenuPage");
export function AppRoutes() {
  return (
    <Suspense fallback={<Loading />}>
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
        <Route path="products/scan-barcodes" element={<ScanBarcodesPage />} />
        <Route path="scan" element={<ScanPage />} />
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
        <Route path="cyber/downloads" element={<MediaDownloadPage />} />
        <Route path="cyber/pdf" element={<PdfToolsPage />} />
        <Route path="cyber/protectors" element={<ProtectorsPage />} />
        <Route path="cyber/protectors/new" element={<NewProtectorPage />} />
        <Route path="cyber/protectors/import" element={<ProtectorImportPage />} />
        <Route path="cyber/protectors/changes" element={<FitChangesPage />} />
        <Route path="cyber/protectors/:protectorId" element={<ProtectorPage />} />
        <Route path="cyber/workers" element={<WorkersPage />} />
        <Route path="chama" element={<ChamaHomePage />} />
        <Route path="chama/setup" element={<ChamaSetupPage />} />
        <Route path="chama/:id" element={<ChamaDetailPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
    </Suspense>
  );
}
