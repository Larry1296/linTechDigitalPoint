import { fireEvent, render, screen } from "@testing-library/react";
import { PDFDocument } from "@cantoo/pdf-lib";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
vi.mock("../../core/api/client", () => ({ api: vi.fn(), apiBlob: vi.fn(), apiUrl: (path) => path }));
vi.mock("./pdfPictures", () => ({ openPictures: async () => ({ draw: async () => {}, close: () => {} }) }));
import { api } from "../../core/api/client";
import { makePdfs, readPages, writePages } from "./pdfTools";
import { PdfToolsPage } from "./PdfToolsPage";

let written;
// Each page is as wide as its number, so it can be told apart once it is in another PDF.
async function pdf(name, widths, change) {
  const made = await PDFDocument.create();
  widths.forEach((width) => made.addPage([width, 500]));
  await change?.(made);
  const bytes = await made.save();
  return Object.assign(new File([bytes], name, { type: "application/pdf" }), { arrayBuffer: async () => bytes.slice().buffer });
}
const widths = async (blob) => {
  const bytes = await new Promise((resolve) => { const reader = new FileReader(); reader.onload = () => resolve(reader.result); reader.readAsArrayBuffer(blob); });
  return (await PDFDocument.load(bytes)).getPages().map((page) => page.getWidth());
};
const choose = (...files) => fireEvent.change(screen.getByLabelText("Choose PDFs"), { target: { files } });

beforeEach(() => {
  written = {};
  window.showDirectoryPicker = vi.fn(async () => ({ name: "Flash", removeEntry: async () => {}, getFileHandle: async (name, options) => {
    if (!options?.create) throw new DOMException("none", "NotFoundError");
    return { createWritable: async () => ({ write: async (data) => { written[name] = data; }, close: async () => {}, abort: async () => {} }) };
  } }));
});
afterEach(() => { delete window.showDirectoryPicker; });
const toFlash = async () => { fireEvent.click(screen.getByRole("button", { name: "Downloads" })); await screen.findByRole("button", { name: "Flash" }); };

it("joins several PDFs into one, in the order shown, with nothing sent to the server", async () => {
  render(<PdfToolsPage />);
  choose(await pdf("ID.pdf", [101]), await pdf("Certificate.pdf", [201, 202]));
  expect(await screen.findByRole("button", { name: "Join into one PDF (3 pages)" })).toBeEnabled();
  fireEvent.click(screen.getByRole("button", { name: "Move Certificate up" }));
  await toFlash();
  fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Job application: Ann" } });
  fireEvent.click(screen.getByRole("button", { name: /Join into one PDF/ }));
  expect(await screen.findByText("Saved in “Flash” as “Job application Ann.pdf” (3 pages).")).toBeInTheDocument();
  expect(await widths(written["Job application Ann.pdf"])).toEqual([201, 202, 101]);
  expect(api).not.toHaveBeenCalled();
});

it("takes out only the pages pressed or typed, as one PDF or one for each page", async () => {
  render(<PdfToolsPage />);
  choose(await pdf("Scan.pdf", [101, 102, 103, 104, 105]));
  fireEvent.click(await screen.findByRole("button", { name: "None" }));
  expect(screen.getByRole("button", { name: "Choose the pages" })).toBeDisabled();
  for (const page of [4, 2, 3]) fireEvent.click(screen.getByRole("button", { name: `Page ${page}` }));
  expect(screen.getByLabelText("Pages to take")).toHaveValue("2-4");
  await toFlash();
  fireEvent.click(screen.getByRole("button", { name: "Save 3 pages as a PDF" }));
  expect(await screen.findByText(/Saved in “Flash” as “Scan pages 2-4.pdf”/)).toBeInTheDocument();
  expect(await widths(written["Scan pages 2-4.pdf"])).toEqual([102, 103, 104]);
  fireEvent.change(screen.getByLabelText("Pages to take"), { target: { value: "9" } });
  expect(screen.getByText("It has 5 pages only.")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("Pages to take"), { target: { value: "1, 5" } });
  fireEvent.change(screen.getByLabelText("Save as"), { target: { value: "each" } });
  fireEvent.click(screen.getByRole("button", { name: "Save 2 PDFs" }));
  expect(await screen.findByText(/2 PDFs saved in “Flash”/)).toBeInTheDocument();
  expect(await widths(written["Scan page 5.pdf"])).toEqual([105]);
});

it("asks for the password of a locked PDF, and says when a file is not a PDF", async () => {
  render(<PdfToolsPage />);
  const broken = Object.assign(new File(["x"], "photo.pdf"), { arrayBuffer: async () => new TextEncoder().encode("not a pdf").buffer });
  choose(await pdf("Statement.pdf", [101], (made) => made.encrypt({ userPassword: "1234", ownerPassword: "boss" })), broken);
  expect(await screen.findByText("This file cannot be read as a PDF. It may be damaged.")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Remove photo" }));
  const open = async (password) => { fireEvent.change(await screen.findByLabelText("Password of Statement"), { target: { value: password } }); fireEvent.click(screen.getByRole("button", { name: "Open" })); };
  await open("9999");
  expect(await screen.findByText("That is not its password. Try again.")).toBeInTheDocument();
  await open("1234");
  expect(await screen.findByRole("button", { name: "Save 1 page as a PDF" })).toBeEnabled();
});

it("keeps what was filled in on a form", async () => {
  const form = await pdf("KRA.pdf", [300], (made) => { const field = made.getForm().createTextField("pin"); field.setText("A001"); field.addToPage(made.getPage(0)); });
  const [{ blob }] = await makePdfs([{ file: form, password: "", pages: [1] }]);
  expect(await widths(blob)).toEqual([300]);
  expect(blob.size).toBeGreaterThan(900);
});

it("reads and writes pages as people do", () => {
  expect(readPages("1 - 3, 5 8-", 9).pages).toEqual([1, 2, 3, 5, 8, 9]);
  expect(readPages("3-1", 9).error).toMatch("1-3");
  expect(readPages("two", 9).error).toMatch("1-3, 5");
  expect(writePages([5, 1, 3, 2])).toBe("1-3, 5");
});
