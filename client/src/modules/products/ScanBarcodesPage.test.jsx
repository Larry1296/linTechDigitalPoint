import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
import { ScanBarcodesPage } from "./ScanBarcodesPage";
import { api } from "../../core/api/client";
import { confirmAction } from "../../core/ui/alerts";

vi.mock("../../core/api/client", () => ({ api: vi.fn() }));
vi.mock("../../core/ui/alerts", () => ({ confirmAction: vi.fn(async () => true) }));
vi.mock("../storefront/components/ProductSearch", () => ({ ProductSearch: ({ onSelect }) => <div>
  <button type="button" onClick={() => onSelect({ id: 7, product_name: "Amaya cable", variant_name: "1.2m", sku: "AMAYA", barcode: null })}>Pick Amaya cable</button>
  <button type="button" onClick={() => onSelect({ id: 8, product_name: "Padlock", variant_name: "Standard", sku: "PAD", barcode: "2100000000088" })}>Pick Padlock</button>
</div> }));
vi.mock("../../core/scanner/CameraScanner", () => ({ beep: vi.fn(), CameraScanner: ({ onCode }) => <div>
  <button type="button" onClick={() => onCode("6161101234567")}>Show known</button>
  <button type="button" onClick={() => onCode("6009876543210")}>Show new</button>
</div> }));

let posts;
beforeEach(() => {
  vi.clearAllMocks();
  posts = [];
  api.mockImplementation(async (path, options) => {
    if (options?.method === "POST") {
      posts.push([path, JSON.parse(options.body)]);
      if (path.endsWith("/8/") && !JSON.parse(options.body).replace) throw Object.assign(new Error("has"), { data: { code: "has_barcode", current: "2100000000088" } });
      return {};
    }
    if (path.includes("6161101234567")) return [{ id: 3, product_name: "Charger", variant_name: "Standard", sku: "CHG", barcode: "6161101234567" }];
    return [];
  });
});

it("says a barcode already saved, and saves a new one on the item picked, then waits for the next", async () => {
  render(<MemoryRouter><ScanBarcodesPage /></MemoryRouter>);
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Show known" })); });
  expect(screen.getByText(/is already saved on/)).toHaveTextContent("6161101234567 is already saved on Charger");
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Show new" })); });
  expect(screen.getByRole("heading", { name: "Which item has the barcode 6009876543210?" })).toBeInTheDocument();
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Pick Amaya cable" })); });
  expect(posts).toEqual([["/api/v1/catalog/barcodes/link/7/", { barcode: "6009876543210", replace: false }]]);
  expect(screen.getByRole("region", { name: "Saved just now" })).toHaveTextContent("Amaya cable · 1.2m · 6009876543210");
  expect(screen.queryByRole("heading", { name: /Which item/ })).toBeNull();
});

it("asks before the maker's barcode replaces the shop's own label code", async () => {
  render(<MemoryRouter><ScanBarcodesPage /></MemoryRouter>);
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Show new" })); });
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Pick Padlock" })); });
  expect(confirmAction).toHaveBeenCalledWith(expect.objectContaining({ text: expect.stringContaining("shop's own label code 2100000000088") }));
  await waitFor(() => expect(posts.at(-1)).toEqual(["/api/v1/catalog/barcodes/link/8/", { barcode: "6009876543210", replace: true }]));
});

it("looks up a barcode typed or sent by a USB scanner", async () => {
  render(<MemoryRouter><ScanBarcodesPage /></MemoryRouter>);
  fireEvent.change(screen.getByLabelText(/Or type the barcode/), { target: { value: "6161101234567" } });
  await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Look it up" })); });
  expect(screen.getByText(/is already saved on/)).toHaveTextContent("Charger");
});
