import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";
import { ProductForm } from "./ProductForm";
import { api } from "../../core/api/client";

const CHARGER = { product_id: 2, variant_id: 5, name: "Charger", variant_name: "Standard", barcode: "6161101234567", category_id: 9, category: "Power",
  selling_price: "500.00", minimum_price: "0", minimum_stock: "0", target_stock: "0", shelf: null, has_image: true, available: "4", missing: [] };
vi.mock("../../core/api/client", () => ({ api: vi.fn(), apiUrl: (path) => path }));
vi.mock("../../core/auth/AuthContext", () => ({ useAuth: () => ({ user: { permissions: [], organization: { enabled_modules: [] } } }) }));
vi.mock("../../core/scanner/CameraScanner", () => ({ beep: vi.fn(), CameraScanner: ({ onCode }) => <button type="button" onClick={() => onCode("6161101234567")}>Show charger</button> }));

it("Add Product: scanning a barcode another item has opens that item's details in a popup instead of making a second product", async () => {
  api.mockImplementation(async (path, options) => {
    if (options?.method === "POST") return { receipt_id: null, variant_id: 5, product_id: 2 };
    if (path.includes("/inventory/scan/?barcode=6161101234567")) return { barcode: "6161101234567", found: CHARGER };
    if (path.includes("categories")) return [{ id: 9, name: "Power", path: "Power" }];
    return [];
  });
  await act(async () => { render(<MemoryRouter><ProductForm zones={[]} onSaved={() => {}} /></MemoryRouter>); });
  fireEvent.click(screen.getByRole("button", { name: "Scan" }));
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Show charger" })); });
  const popup = await screen.findByRole("dialog", { name: "Item details" });
  expect(within(popup).getByLabelText("Product name")).toHaveValue("Charger");
  await act(async () => { fireEvent.click(within(popup).getByRole("button", { name: "Confirm details" })); });
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(screen.getByRole("status")).toHaveTextContent("Charger already has the barcode 6161101234567");
});
