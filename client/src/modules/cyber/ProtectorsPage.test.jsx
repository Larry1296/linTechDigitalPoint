import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
const auth = vi.hoisted(() => ({ role: "OWNER" }));
vi.mock("../../core/api/client", () => ({ api: vi.fn(), apiUrl: (path) => path, privateBlob: vi.fn() }));
vi.mock("../../core/ui/alerts", () => ({ askForm: vi.fn(), confirmAction: vi.fn(async () => true) }));
vi.mock("../../core/auth/AuthContext", () => ({ useAuth: () => ({ user: { roles: [auth.role] } }) }));
import { api } from "../../core/api/client";
import { askForm, confirmAction } from "../../core/ui/alerts";
import { ProtectorImportPage } from "./ProtectorImportPage";
import { ProtectorPage } from "./ProtectorPage";
import { ProtectorsPage } from "./ProtectorsPage";

const AT = "/api/v1/cyber/protectors/";
const glass = { id: 1, product: 5, code: "SP-001", name: "Waterdrop glass", brand: "Kuulaa", type: "11D", notch_style: "", place: "Drawer 2", storage_location: "Drawer 2", quantity: "4.000", on_hand: "4.000",
  low_stock_level: "2", low: false, selling_price: "150.00", photo: "", is_active: true, phones: 2 };
const group = (name, exact, protectors) => ({ id: name.length, brand: "Samsung", name, aliases: [], exact, protectors });
let answers, sent;
const at = (path, page) => render(<MemoryRouter initialEntries={[path]}><Routes><Route path="/admin/cyber/protectors" element={<ProtectorsPage />} /><Route path="/admin/cyber/protectors/:protectorId" element={page || <ProtectorPage />} /></Routes></MemoryRouter>);

beforeEach(() => {
  vi.clearAllMocks();
  auth.role = "OWNER";
  sent = [];
  answers = { [AT]: { protectors: [glass], manages: false } };
  api.mockImplementation(async (path, options) => {
    if (options?.method) sent.push([path, options.body && JSON.parse(options.body)]);
    const answer = Object.entries(answers).sort((a, b) => b[0].length - a[0].length).find(([start]) => path.startsWith(start))[1];
    return typeof answer === "function" ? answer(options) : answer;
  });
});

it("finds protectors as the phone is typed, the exact phone apart from others, out of stock last and marked", async () => {
  answers[`${AT}search/`] = { query: "A03", found: true, suggestions: [], groups: [
    group("A03", true, [{ ...glass, fit: "printed" }, { ...glass, id: 2, code: "SP-002", quantity: "0", fit: "unclear" }]), group("A03s", false, [{ ...glass, id: 3, code: "SP-003", fit: "confirmed" }])] };
  at("/admin/cyber/protectors");
  const box = await screen.findByRole("searchbox", { name: "Customer's phone" });
  await waitFor(() => expect(box).toHaveFocus());
  expect(screen.queryByRole("link", { name: "Import protectors" })).not.toBeInTheDocument();
  for (const text of ["A", "A0", "A03"]) fireEvent.change(box, { target: { value: text } });
  const exact = within(await screen.findByRole("region", { name: "Samsung A03" }));
  expect(api.mock.calls.filter(([path]) => path.includes("search/"))).toHaveLength(1); // only once the typing pauses
  const offers = exact.getAllByRole("listitem");
  expect(offers[0]).toHaveTextContent(/SP-001 Waterdrop glass.*Drawer 2.*4 left.*150.*Printed on the packet/);
  expect(offers[1]).toHaveTextContent(/Out of stock.*Test fit first/);
  expect(screen.getByRole("heading", { name: "Other phones with a name like it" })).toBeInTheDocument();
  expect(screen.getByRole("region", { name: "Samsung A03s" })).toHaveTextContent("SP-003");
});

it("says when nothing is listed, and offers similar names only to look up", async () => {
  answers[`${AT}search/`] = { query: "spark 8d", found: false, groups: [], suggestions: [{ id: 9, brand: "Tecno", name: "Spark 8C" }] };
  at("/admin/cyber/protectors");
  fireEvent.change(await screen.findByRole("searchbox"), { target: { value: "spark 8d" } });
  expect(await screen.findByText("No protector listed for this phone")).toBeInTheDocument();
  expect(screen.getByRole("region", { name: "Similar names" })).toHaveTextContent("not known to fit");
  fireEvent.click(screen.getByRole("button", { name: "Tecno Spark 8C" }));
  expect(screen.getByRole("searchbox")).toHaveValue("Tecno Spark 8C");
});

it("saves a tested fit with one tap and can undo it", async () => {
  answers[`${AT}search/`] = { query: "a03", found: true, suggestions: [], groups: [group("A03", true, [{ ...glass, fit: "printed" }])] };
  answers[`${AT}1/fit/`] = { status: "does_not_fit", change: { id: 77, phone: "Samsung A03", code: "SP-001", new_status: "does_not_fit" } };
  answers[`${AT}changes/77/undo/`] = { status: "printed" };
  at("/admin/cyber/protectors");
  fireEvent.change(await screen.findByRole("searchbox"), { target: { value: "a03" } });
  fireEvent.click(await screen.findByRole("button", { name: "Doesn't fit Samsung A03, SP-001" }));
  fireEvent.click(await screen.findByRole("button", { name: "Undo" }));
  await waitFor(() => expect(screen.queryByRole("button", { name: "Undo" })).not.toBeInTheDocument());
  expect(sent).toEqual([[`${AT}1/fit/`, { phone: 3, fits: false }], [`${AT}changes/77/undo/`, {}]]);
});

it("shows staff no buying price or editing, and takes a broken one off the stock", async () => {
  answers[`${AT}1/`] = { ...glass, notes: "", manages: false, can_damage: true, history: [], brands: [{ brand: "Samsung", phones: [{ id: 3, brand: "Samsung", name: "A03", aliases: [], fit: "printed", note: "" }] }] };
  askForm.mockResolvedValue({ quantity: "1", note: "" });
  at("/admin/cyber/protectors/1");
  fireEvent.click(await screen.findByRole("button", { name: "Broken during fitting" }));
  await waitFor(() => expect(sent).toHaveLength(1));
  expect(sent[0]).toEqual([`${AT}1/damaged/`, expect.objectContaining({ quantity: 1 })]);
  expect(screen.queryByText("Buying price")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Edit" })).not.toBeInTheDocument();
});

it("sends only what was changed when editing", async () => {
  answers[`${AT}1/`] = { ...glass, buying_price: "50", profit: "100", notes: "", manages: true, can_damage: true, history: [], brands: [] };
  answers[`${AT}import/`] = { rows: [{ id: 1, code: "SP-001", action: "updated", errors: [], warnings: [] }], seen: "abc" };
  at("/admin/cyber/protectors/1");
  fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
  fireEvent.change(screen.getByLabelText("Selling price, with fitting"), { target: { value: "200" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(sent).toHaveLength(2));
  expect(sent[1][1]).toEqual({ data: { code: "SP-001", selling_price: "200" }, seen: "abc", form: true, commit: true });
});

it("shows what an import changes, asks about warnings, and saves exactly what was checked", async () => {
  const row = { number: 1, code: "SP-001", name: "Glass", action: "updated", errors: [], warnings: ["This sets the stock to 0."], changes: [{ field: "quantity", old: "4", new: "0" }],
    phones: { new: 0, changed: 0, same: 0, kept: ["Samsung A03 (confirmed)"], names: [{ phone: "Samsung A03", status: "printed", aliases: [], action: "kept" }] } };
  const summary = { new: 0, updated: 1, same: 0, error: 0 };
  answers[`${AT}import/`] = { rows: [row], summary, new_phones: 0, seen: "abc" };
  at("/admin/cyber/protectors/import", <ProtectorImportPage />);
  fireEvent.change(screen.getByLabelText(/Paste the JSON/), { target: { value: "[1]" } });
  fireEvent.click(screen.getByRole("button", { name: "Check it" }));
  const result = within(await screen.findByRole("region", { name: "What will change" }));
  expect(result.getByText("This sets the stock to 0.")).toBeInTheDocument();
  expect(result.getByText(/kept as tested/)).toBeInTheDocument();
  fireEvent.click(result.getByRole("button", { name: "Save 1" }));
  expect(await screen.findByText("0 new, 1 updated, 0 without change.")).toBeInTheDocument();
  expect(confirmAction).toHaveBeenCalled();
  expect(sent.map(([, body]) => [body.data, body.commit, body.seen])).toEqual([["[1]", undefined, undefined], ["[1]", true, "abc"]]);
});

it("does not save while there is an error, and is closed to staff", async () => {
  answers[`${AT}import/`] = { rows: [{ number: 1, code: "SP-1", name: "", action: "error", errors: ["A new protector needs its quantity."], warnings: [], changes: [], phones: { new: 0, changed: 0, kept: [], names: [] } }],
    summary: { new: 0, updated: 0, same: 0, error: 1 }, new_phones: 0, seen: "x" };
  const { unmount } = at("/admin/cyber/protectors/import", <ProtectorImportPage />);
  fireEvent.change(screen.getByLabelText(/Paste the JSON/), { target: { value: "{}" } });
  fireEvent.click(screen.getByRole("button", { name: "Check it" }));
  expect(await screen.findByText("A new protector needs its quantity.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^Save/ })).not.toBeInTheDocument();
  unmount();
  auth.role = "EMPLOYEE";
  at("/admin/cyber/protectors/import", <ProtectorImportPage />);
  expect(screen.getByRole("alert")).toHaveTextContent("Only the business owner");
});

it.each([["How many in stock", "quantity"], ["Buying price of the next ones", "buying price"], ["Selling price, with fitting", "selling price"]])("shows an error when %s is cleared, and saves nothing", async (label, name) => {
  answers[`${AT}1/`] = { ...glass, buying_price: "50", profit: "100", notes: "", manages: true, can_damage: true, history: [], brands: [] };
  at("/admin/cyber/protectors/1");
  fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
  const box = screen.getByLabelText(label);
  fireEvent.change(box, { target: { value: "" } });
  expect(box).toBeRequired();
  fireEvent.submit(box.closest("form")); // even if the browser's own check is passed by
  expect(await screen.findByText(new RegExp(`Enter the ${name}`))).toBeInTheDocument();
  expect(sent).toEqual([]);
});

it("shows how many an import adds to what is there", async () => {
  answers[`${AT}import/`] = { rows: [{ number: 1, code: "SP-001", name: "Glass", action: "updated", added: "3", errors: [], warnings: [], changes: [{ field: "quantity", old: "5", new: "8" }], phones: { new: 0, changed: 0, kept: [], names: [] } }],
    summary: { new: 0, updated: 1, same: 0, error: 0 }, new_phones: 0, seen: "x" };
  at("/admin/cyber/protectors/import", <ProtectorImportPage />);
  fireEvent.change(screen.getByLabelText(/Paste the JSON/), { target: { value: "{}" } });
  fireEvent.click(screen.getByRole("button", { name: "Check it" }));
  expect(await screen.findByRole("region", { name: "What will change" })).toHaveTextContent("5 → 8 (3 added)");
});
