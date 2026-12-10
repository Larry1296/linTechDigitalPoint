import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, onTestFinished, vi } from "vitest";
vi.mock("../core/api/client", async (original) => ({ ...(await original()), api: vi.fn() }));
vi.mock("../modules/assistant/BusinessAssistant", () => ({ BusinessAssistant: () => null }));
vi.mock("../modules/billing/SubscriptionBanner", () => ({ SubscriptionBanner: () => null }));
const auth = vi.hoisted(() => ({ modules: [], sector: "cyber_shop" }));
vi.mock("../core/auth/AuthContext", () => ({ useAuth: () => ({ lock: vi.fn(), logout: vi.fn(), user: {
  username: "owner", roles: ["OWNER"], memberships: [{ organization: { id: 1, name: "LinTech" } }], branches: [],
  permissions: ["commerce.add_sale", "commerce.view_sale", "catalog.view_product", "cyber.view_cyberjob", "mpesa.view_mpesasession", "mpesa.view_mpesacommissionentry", "accounting.view_profit", "chama.view_chama"],
  organization: { id: 1, name: "LinTech", enabled_modules: auth.modules, sector: auth.sector, subscription: {} } } }) }));
import { api } from "../core/api/client";
import { StaffLayout } from "./StaffLayout";

beforeEach(() => {
  vi.clearAllMocks();
  auth.sector = "cyber_shop";
  api.mockImplementation(async (path) => (path === "/api/v1/cyber/services/"
    ? [{ id: 4, name: "Printing", active: true }, { id: 5, name: "Typing", active: true }, { id: 6, name: "Lamination", active: false }] : []));
});

const renderAt = async (path) => {
  await act(async () => { render(<MemoryRouter initialEntries={[path]}><StaffLayout /></MemoryRouter>); });
  return screen.getByRole("complementary");
};

it("keeps the sidebar always open beside the page on a large screen, with no menu button", async () => {
  auth.modules = ["pos", "inventory"];
  render(<MemoryRouter initialEntries={["/admin/pos"]}><StaffLayout /></MemoryRouter>);
  await act(async () => {});
  const sidebar = screen.getByRole("complementary");
  expect(screen.queryByRole("button", { name: "Open dashboard menu" })).toBeNull();
  fireEvent.click(within(sidebar).getByRole("link", { name: "Sales History" }));
  expect(screen.getByRole("complementary")).toBeInTheDocument();
});

const onPhone = () => {
  window.matchMedia = (query) => ({ matches: query === "(max-width: 1023px)", addEventListener() {}, removeEventListener() {} });
  onTestFinished(() => { window.matchMedia = () => ({ matches: false, addEventListener() {}, removeEventListener() {} }); });
};

it("on phones and tablets keeps the full menu hidden until More opens it, and choosing a link hides it again", async () => {
  auth.modules = ["pos", "inventory"];
  onPhone();
  render(<MemoryRouter initialEntries={["/admin/pos"]}><StaffLayout /></MemoryRouter>);
  await act(async () => {});
  expect(screen.queryByRole("complementary")).toBeNull();
  const more = screen.getByRole("button", { name: "More" });
  expect(more).toHaveAttribute("aria-expanded", "false");
  fireEvent.click(more);
  const sidebar = screen.getByRole("complementary");
  expect(more).toHaveAttribute("aria-expanded", "true");
  fireEvent.click(within(sidebar).getByRole("link", { name: "Sales History" }));
  expect(screen.queryByRole("complementary")).toBeNull();
  expect(screen.getByRole("button", { name: "More" })).toHaveAttribute("aria-expanded", "false");
});

it("on phones shows the app's tabs for the business's own parts, with Back in the bar only below a tab's own page", async () => {
  auth.modules = ["pos", "inventory", "mpesa", "chama"];
  onPhone();
  render(<MemoryRouter initialEntries={["/admin/mpesa/commission"]}><StaffLayout /></MemoryRouter>);
  await act(async () => {});
  const tabs = screen.getByRole("navigation", { name: "Main pages" });
  expect(within(tabs).getAllByRole("link").map((link) => link.textContent)).toEqual(["Home", "Sell", "M-Pesa", "Stock"]);
  expect(within(tabs).getByRole("link", { name: "M-Pesa" })).toHaveClass("active");
  expect(screen.getByRole("button", { name: "Back" })).toBeInTheDocument();
  expect(screen.queryByText("Powered by")).toBeNull();
  fireEvent.click(within(tabs).getByRole("link", { name: "Sell" }));
  expect(screen.queryByRole("button", { name: "Back" })).toBeNull();
});

it("groups the menu by business and opens only the group of the page shown; services open as full pages, not menu items", async () => {
  auth.modules = ["pos", "inventory", "services", "mpesa", "reports"];
  const sidebar = await renderAt("/admin/cyber/income/4");
  const cyber = within(sidebar).getByRole("button", { name: "Cyber Services" });
  const shop = within(sidebar).getByRole("button", { name: "Shop Management" });
  const agent = within(sidebar).getByRole("button", { name: "M-Pesa Agent" });
  expect(cyber).toHaveAttribute("aria-expanded", "true");
  expect(shop).toHaveAttribute("aria-expanded", "false");
  expect(within(sidebar).getByRole("link", { name: "Income by service" })).toHaveClass("active");
  expect(within(sidebar).queryByRole("link", { name: "Printing" })).toBeNull();
  expect(within(sidebar).queryByRole("link", { name: "Point of Sale" })).toBeNull();
  fireEvent.click(shop);
  expect(within(sidebar).getByRole("link", { name: "Point of Sale" })).toBeVisible();
  fireEvent.click(agent);
  expect(within(sidebar).getByRole("link", { name: "Agent desk" })).toHaveAttribute("href", "/admin/mpesa");
});

it("shows only the businesses that are switched on", async () => {
  auth.modules = ["pos", "inventory"];
  const sidebar = await renderAt("/admin/pos");
  expect(within(sidebar).getByRole("button", { name: "Shop Management" })).toHaveAttribute("aria-expanded", "true");
  expect(within(sidebar).queryByRole("button", { name: "Cyber Services" })).toBeNull();
  expect(within(sidebar).queryByRole("button", { name: "M-Pesa Agent" })).toBeNull();
});

it("shows the chama only to a business that chose it, and names services for the business, not Cyber", async () => {
  auth.modules = ["pos", "inventory", "services"];
  auth.sector = "other_mixed";
  const sidebar = await renderAt("/admin/pos");
  expect(within(sidebar).queryByRole("button", { name: "Chama" })).toBeNull();
  expect(within(sidebar).queryByRole("button", { name: "Cyber Services" })).toBeNull();
  expect(within(sidebar).getByRole("button", { name: "Services" })).toBeInTheDocument();
});

it("shows the chama when it was chosen", async () => {
  auth.modules = ["pos", "inventory", "chama"];
  const sidebar = await renderAt("/admin/pos");
  expect(within(sidebar).getByRole("button", { name: "Chama" })).toBeInTheDocument();
});

it("highlights only the M-Pesa page shown, not the Agent desk as well", async () => {
  auth.modules = ["mpesa"];
  const sidebar = await renderAt("/admin/mpesa/commission");
  expect(within(sidebar).getByRole("link", { name: "Commission" })).toHaveClass("active");
  expect(within(sidebar).getByRole("link", { name: "Agent desk" })).not.toHaveClass("active");
});
