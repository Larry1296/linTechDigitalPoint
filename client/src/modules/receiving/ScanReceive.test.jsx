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

it("Receive stock: scanning an item's barcode picks it; a barcode no item has offers to create it with that barcode", async () => {
  render(<MemoryRouter><QuickReceivePage /></MemoryRouter>);
  fireEvent.click(screen.getByRole("button", { name: "Scan item barcode" }));
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Show charger" })); });
  expect(await screen.findByText(/This exact product/)).toBeInTheDocument();
  expect(screen.getByText(/Charger Standard · CHG · 4 in stock/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Choose another item" }));
  fireEvent.click(screen.getByRole("button", { name: "Scan item barcode" }));
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Show new item" })); });
  expect(screen.getByRole("alert")).toHaveTextContent("No item has the barcode 6009876543210 yet.");
  expect(screen.getByRole("link", { name: "Create it with this barcode and receive it" })).toHaveAttribute("href", "/admin/receive?barcode=6009876543210");
});

it("Receive several items: a scanned barcode chooses the item on the line, an unknown one opens a new product with it filled in", async () => {
  render(<MemoryRouter><ReceivePage /></MemoryRouter>);
  await screen.findByRole("option", { name: "Power" });
  fireEvent.change(screen.getByLabelText("Category"), { target: { value: "1" } });
  fireEvent.click(screen.getByRole("button", { name: "Continue to items" }));
  fireEvent.click(screen.getByRole("button", { name: "Scan item barcode" }));
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Show charger" })); });
  expect(screen.getByLabelText("Item")).toHaveValue("5");
  fireEvent.click(screen.getByRole("button", { name: "Scan item barcode" }));
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Show new item" })); });
  expect(screen.getByText(/No product has the barcode 6009876543210 yet/)).toBeInTheDocument();
  const form = within(screen.getByRole("heading", { name: "Create product" }).closest("form"));
  expect(form.getByLabelText("Barcode")).toHaveValue("6009876543210");
});
