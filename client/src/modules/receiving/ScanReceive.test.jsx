import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
import { QuickReceivePage } from "./QuickReceivePage";
import { ReceivePage } from "./ReceivePage";
import { api } from "../../core/api/client";

vi.mock("../../core/api/client", () => ({ api: vi.fn(), apiUrl: (path) => path }));
vi.mock("../../core/auth/AuthContext", () => ({ useAuth: () => ({ user: { permissions: [] } }) }));
vi.mock("../../core/scanner/CameraScanner", () => ({ beep: vi.fn(), CameraScanner: ({ onCode }) => <div>
  <button type="button" onClick={() => onCode("6161101234567")}>Show charger</button>
  <button type="button" onClick={() => onCode("6009876543210")}>Show new item</button>
</div> }));

const charger = { id: 5, product_id: 2, product_name: "Charger", variant_name: "Standard", sku: "CHG", barcode: "6161101234567", available: "4",
  selling_price: "500", category_id: 1, category: "Power" };
const zones = [{ id: 1, active: true, name: "Right", stacks: [{ id: 2, active: true, code: "R01", display_name: "Right rack", categories: [{ id: 1 }],
  levels: [{ id: 3, active: true, number: 1, shelves: [{ id: 4, active: true, code: "R01-L1-S1", display_name: "Compartment 1" }] }] }] }];
beforeEach(() => {
  vi.clearAllMocks();
  localStorage.clear();
  sessionStorage.clear();
  api.mockImplementation(async (path) => {
    if (path.includes("/variants/search/")) return path.includes("6161101234567") || path.endsWith("search/") ? [charger] : [];
    if (path.includes("receive-defaults")) return { item: charger, unit_cost: "300", supplier_name: "", shelf: null };
    if (path.includes("locations")) return zones;
    if (path.includes("categories")) return [{ id: 1, name: "Power", rack_names: ["Right rack"] }];
    return [];
  });
});

const FOUND = { product_id: 2, variant_id: 5, name: "Charger", variant_name: "Standard", sku: "CHG", barcode: "6161101234567", category_id: 1,
  category: "Power", brand_id: null, brand: "", selling_price: "500.00", minimum_price: "0.00", minimum_stock: "0.000", target_stock: "0.000",
  shelf: null, has_image: false, available: "4", unit_cost: "300.00", supplier_name: "Luthuli", missing: ["brand", "minimum_price"] };
const scanApi = (posted) => async (path, options) => {
  if (options?.method === "POST") { posted.push([path, options.body instanceof FormData ? "form" : JSON.parse(options.body)]); return { receipt_id: 9, receipt_number: "REC-9", product_id: 2, variant_id: 5 }; }
  if (path.includes("/inventory/scan/?barcode=6161101234567")) return { barcode: "6161101234567", found: FOUND, habit: { document_status: "NO_DOCUMENT", payment_method: "" } };
  if (path.includes("/inventory/scan/?barcode=6009876543210&variant=")) return { barcode: "6009876543210", found: { ...FOUND, barcode: "", variant_id: 6, name: "Earphones" }, habit: {} };
  if (path.includes("/inventory/scan/?barcode=6009876543210&name=")) return { barcode: "6009876543210", found: null, habit: {},
    suggestion: { category_id: 1, category: "Power", brand_id: 3, brand: "Oraimo", shelf: null, sku: "OR-20W", selling_price: "1200.00",
      minimum_price: "1000.00", minimum_stock: "2.000", target_stock: "6.000", like: "Oraimo charger" },
    similar: [{ variant_id: 6, name: "Earphones", variant_name: "Standard", category: "Power", barcode: "", selling_price: "200" }] };
  if (path.includes("/inventory/scan/")) return { barcode: "6009876543210", found: null, habit: { document_status: "NO_DOCUMENT", payment_method: "" }, suggestion: null, similar: [] };
  if (path.includes("/inventory/categories/available/")) return [{ id: 1, name: "Power" }];
  if (path.includes("/catalog/brands/")) return [{ id: 3, name: "Oraimo" }];
  return [];
};

it("Receive stock: scanning a known item opens its details filled in, says what is missing, and saves them with the delivery", async () => {
  const posted = [];
  api.mockImplementation(scanApi(posted));
  render(<MemoryRouter><QuickReceivePage /></MemoryRouter>);
  fireEvent.click(screen.getByRole("button", { name: "Scan item barcode" }));
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Show charger" })); });
  const form = await screen.findByRole("form", { name: "Scanned item" });
  expect(within(form).getByRole("heading", { name: "Charger" })).toBeInTheDocument();
  expect(within(form).getByLabelText("Product name")).toHaveValue("Charger");
  expect(within(form).getByLabelText(/^Selling price/)).toHaveValue(500);
  expect(within(form).getByLabelText("Buying price for one")).toHaveValue(300);
  expect(within(form).getByRole("note")).toHaveTextContent("Missing for full details: Brand · Lowest price · Minimum stock · Target stock · Photo");
  fireEvent.change(within(form).getByLabelText(/^Minimum stock/), { target: { value: "3" } });
  fireEvent.change(within(form).getByLabelText(/^Target stock/), { target: { value: "10" } });
  expect(within(form).getByRole("note")).toHaveTextContent("Missing for full details: Brand · Lowest price · Photo");
  fireEvent.change(within(form).getByLabelText("Quantity received"), { target: { value: "6" } });
  await act(async () => { fireEvent.click(within(form).getByRole("button", { name: "Save and receive" })); });
  expect(posted[0]).toEqual(["/api/v1/inventory/scan/receive/", expect.objectContaining({ barcode: "6161101234567", variant_id: 5, name: "Charger",
    category_id: 1, selling_price: "500", minimum_stock: "3", target_stock: "10", quantity: "6", unit_cost: "300",
    receipt: expect.objectContaining({ supplier_name: "Luthuli", document_status: "NO_DOCUMENT" }) })]);
  expect(await screen.findByText(/6 × Charger added/)).toBeInTheDocument();
});

it("Receive stock: a new barcode starts a new product whose category, brand and prices are suggested from the name typed", async () => {
  const posted = [];
  api.mockImplementation(scanApi(posted));
  render(<MemoryRouter><QuickReceivePage /></MemoryRouter>);
  fireEvent.change(screen.getByLabelText(/Or type the barcode/), { target: { value: "6009876543210" } });
  fireEvent.click(screen.getByRole("button", { name: "Open it" }));
  const form = await screen.findByRole("form", { name: "Scanned item" });
  expect(within(form).getByRole("heading", { name: "New item" })).toBeInTheDocument();
  vi.useFakeTimers();
  try {
    fireEvent.change(within(form).getByLabelText("Product name"), { target: { value: "Oraimo 20W charger" } });
    await act(async () => { vi.advanceTimersByTime(450); });
  } finally { vi.useRealTimers(); }
  await act(async () => {});
  expect(within(form).getByLabelText(/^Category/)).toHaveValue("1");
  expect(within(form).getByLabelText(/^Brand/)).toHaveValue("3");
  expect(within(form).getByLabelText(/^Selling price/)).toHaveValue(1200);
  expect(within(form).getAllByText("suggested from Oraimo charger").length).toBeGreaterThan(2);
  // It may be an item recorded without its barcode: choosing it fills in that item instead.
  await act(async () => { fireEvent.click(within(form).getByRole("button", { name: "It's this one" })); });
  expect(within(form).getByRole("heading", { name: "Earphones" })).toBeInTheDocument();
});

it("Receive several items: a scanned barcode opens the item's details in a popup to confirm, then puts it on the line", async () => {
  const posted = [];
  const base = scanApi(posted);
  api.mockImplementation(async (path, options) => {
    if (path.startsWith("/api/v1/inventory/variants/search/?q=6161101234567")) return [{ id: 5, product_name: "Charger", name: "Standard", sku: "CHG", barcode: "6161101234567" }];
    if (path.startsWith("/api/v1/inventory/variants/search/")) return [];
    return base(path, options);
  });
  render(<MemoryRouter><ReceivePage /></MemoryRouter>);
  await screen.findByRole("option", { name: "Power" });
  fireEvent.change(screen.getByLabelText("Category"), { target: { value: "1" } });
  fireEvent.click(screen.getByRole("button", { name: "Continue to items" }));
  fireEvent.click(screen.getByRole("button", { name: "Scan item barcode" }));
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Show charger" })); });
  const popup = await screen.findByRole("dialog", { name: "Item details" });
  expect(within(popup).getByLabelText("Product name")).toHaveValue("Charger");
  expect(within(popup).queryByLabelText("Quantity received")).not.toBeInTheDocument();
  await act(async () => { fireEvent.click(within(popup).getByRole("button", { name: "Confirm details" })); });
  expect(posted[0][1]).toEqual(expect.objectContaining({ variant_id: 5, details_only: true }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(screen.getByLabelText("Item")).toHaveValue("5");
  expect(screen.getByText(/Charger confirmed. Enter how many arrived./)).toBeInTheDocument();
});

it("Receive stock: the scanned item opens in a popup over the page", async () => {
  api.mockImplementation(scanApi([]));
  render(<MemoryRouter><QuickReceivePage /></MemoryRouter>);
  fireEvent.click(screen.getByRole("button", { name: "Scan item barcode" }));
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Show charger" })); });
  const popup = await screen.findByRole("dialog", { name: "Item details" });
  expect(within(popup).getByRole("heading", { name: "Charger" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Receive stock", level: 1 })).toBeInTheDocument();
  fireEvent.click(within(popup).getByRole("button", { name: "Cancel" }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});
