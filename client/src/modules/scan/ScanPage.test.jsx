import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
import { ScanPage } from "./ScanPage";
import { api } from "../../core/api/client";

const perms = { list: [] };
vi.mock("../../core/api/client", () => ({ api: vi.fn(), apiUrl: (path) => path }));
vi.mock("../../core/auth/AuthContext", () => ({ useAuth: () => ({ user: { permissions: perms.list } }) }));
vi.mock("../../core/scanner/CameraScanner", () => ({ beep: vi.fn(), CameraScanner: ({ onCode }) => <div data-testid="camera">
  <button type="button" onClick={() => onCode("6161101234567")}>Show charger</button>
</div> }));

const CHARGER = { product_id: 2, variant_id: 5, name: "Charger", variant_name: "Standard", barcode: "6161101234567", category_id: 1, category: "Power",
  selling_price: "500.00", minimum_price: "0", minimum_stock: "0", target_stock: "0", shelf: null, has_image: true, available: "4", missing: [] };
function Till() { const location = useLocation(); return <p>Till got {JSON.stringify(location.state?.sell)}</p>; }
const page = () => render(<MemoryRouter initialEntries={["/admin/scan"]}><Routes>
  <Route path="/admin/scan" element={<ScanPage />} /><Route path="/admin/pos" element={<Till />} /></Routes></MemoryRouter>);

beforeEach(() => {
  perms.list = ["commerce.add_sale", "inventory.add_stockreceipt"];
  api.mockReset();
  api.mockImplementation(async (path) => {
    if (path.includes("/inventory/scan/?barcode=6161101234567")) return { barcode: "6161101234567", found: CHARGER };
    if (path.includes("/inventory/scan/")) return { barcode: "0012345678905", found: null, suggestion: null, similar: [], habit: {} };
    if (path.includes("/inventory/categories/available/")) return [{ id: 1, name: "Power" }];
    return [];
  });
});

it("a scanned item shows its price and stock over the camera, which is off until the sheet closes, and Sell takes it to the till", async () => {
  page();
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Show charger" })); });
  const sheet = screen.getByRole("dialog", { name: "Charger" });
  expect(within(sheet).getByText(/500/)).toBeInTheDocument();
  expect(within(sheet).getByText(/4 in stock/)).toBeInTheDocument();
  expect(screen.queryByTestId("camera")).not.toBeInTheDocument();
  fireEvent.click(within(sheet).getByRole("button", { name: "Scan the next item" }));
  expect(screen.getByTestId("camera")).toBeInTheDocument();
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Show charger" })); });
  fireEvent.click(screen.getByRole("button", { name: "Sell" }));
  fireEvent.change(screen.getByLabelText("How many"), { target: { value: "2" } });
  fireEvent.click(screen.getByRole("button", { name: "Sell at the till" }));
  expect(screen.getByText('Till got {"code":"6161101234567","quantity":2}')).toBeInTheDocument();
});

it("a code typed or sent by a USB scanner that no item has opens the new product form with the barcode fixed", async () => {
  page();
  fireEvent.change(screen.getByLabelText(/Type barcode manually/), { target: { value: " 012345678905 " } });
  await act(async () => { fireEvent.submit(screen.getByLabelText(/Type barcode manually/).closest("form")); });
  const form = await screen.findByRole("form", { name: "Scanned item" });
  expect(within(form).getByRole("heading", { name: "New item" })).toBeInTheDocument();
  expect(within(form).getByLabelText("Barcode")).toHaveAttribute("readonly");
  expect(within(form).getByLabelText("Barcode")).toHaveValue("012345678905");
  expect(within(form).queryByRole("button", { name: "Scan" })).not.toBeInTheDocument();
});

it("someone who only sells sees the item and can sell it, but cannot add stock or new products", async () => {
  perms.list = ["commerce.add_sale"];
  page();
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Show charger" })); });
  expect(screen.getByRole("button", { name: "Sell" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Add stock" })).not.toBeInTheDocument();
});
