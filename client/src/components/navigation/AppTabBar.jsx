import { forwardRef } from "react";
import { NavLink } from "react-router-dom";
import { LayoutDashboard, Menu, ShoppingCart, Smartphone, MonitorCog, ConciergeBell, Box, TabletSmartphone, Users } from "lucide-react";

// The pages a phone reaches in one tap, in the order a business uses them. Each shows only when the business has that
// part switched on and the person may open it; the first three that do become tabs, after Home. Everything else is
// under More, which opens the full menu.
export const TAB_CANDIDATES = [
  { to: "/admin/pos", label: "Sell", icon: ShoppingCart, permission: "commerce.add_sale", module: "pos" },
  { to: "/admin/mpesa", label: "M-Pesa", icon: Smartphone, permission: "mpesa.view_mpesasession", module: "mpesa" },
  { to: "/admin/cyber", label: "Services", icon: MonitorCog, permission: "cyber.view_cyberjob", module: "services" },
  { to: "/admin/rooms", label: "Rooms", icon: ConciergeBell, permission: "hotel.view_stay", module: "rooms" },
  { to: "/admin/products", label: "Stock", icon: Box, permission: "catalog.view_product", module: "inventory" },
  { to: "/admin/mkopa", label: "M-KOPA", icon: TabletSmartphone, permission: "mkopa.view_mkopasale", module: "mkopa" },
  { to: "/admin/chama", label: "Chama", icon: Users, permission: "chama.view_chama", module: "chama" },
];
const HOME = { to: "/admin/dashboard", label: "Home", icon: LayoutDashboard };

export function appTabs(user) {
  const modules = user?.organization?.enabled_modules || [];
  const permissions = user?.permissions || [];
  return [HOME, ...TAB_CANDIDATES.filter((tab) => modules.includes(tab.module) && permissions.includes(tab.permission)).slice(0, 3)];
}

// A tab is the root of its own pages: /admin/mpesa/commission still lights M-Pesa.
export const tabFor = (tabs, pathname) => tabs.find(({ to }) => pathname === to || pathname.startsWith(`${to}/`));

// The bottom bar of the installed app (phones and tablets): Home, up to three of the business's own parts, and More.
export const AppTabBar = forwardRef(function AppTabBar({ tabs, menuOpen, onMore, onNavigate }, moreRef) {
  return (
    <nav className="appTabBar" aria-label="Main pages">
      {tabs.map(({ to, label, icon: Icon }) => (
        <NavLink key={to} to={to} className="appTab" onClick={onNavigate} end={to === HOME.to}>
          <Icon size={22} aria-hidden="true" />
          <span>{label}</span>
        </NavLink>
      ))}
      <button ref={moreRef} type="button" className={`appTab${menuOpen ? " active" : ""}`} aria-expanded={menuOpen}
        aria-controls="business-sidebar" onClick={onMore}>
        <Menu size={22} aria-hidden="true" />
        <span>More</span>
      </button>
    </nav>
  );
});
