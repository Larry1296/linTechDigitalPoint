import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { BarcodeInput } from "./BarcodeInput";

vi.mock("./CameraScanner", () => ({ beep: vi.fn(), CameraScanner: ({ onCode }) => <button type="button" onClick={() => onCode("6161101234567")}>Show barcode</button> }));

it("fills the barcode box from the camera and closes it, inside a plain form", () => {
  render(<form aria-label="f"><label>Barcode<BarcodeInput name="barcode" /></label></form>);
  fireEvent.click(screen.getByRole("button", { name: "Scan" }));
  fireEvent.click(screen.getByRole("button", { name: "Show barcode" }));
  expect(screen.getByLabelText("Barcode")).toHaveValue("6161101234567");
  expect(new FormData(screen.getByRole("form")).get("barcode")).toBe("6161101234567");
  expect(screen.queryByRole("button", { name: "Show barcode" })).toBeNull();
});

it("tells its owner the code read when controlled", () => {
  const onChange = vi.fn();
  render(<BarcodeInput value="" onChange={onChange} />);
  fireEvent.click(screen.getByRole("button", { name: "Scan" }));
  fireEvent.click(screen.getByRole("button", { name: "Show barcode" }));
  expect(onChange).toHaveBeenCalledWith("6161101234567");
});
