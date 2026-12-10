import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { PrintLetterhead } from "./PrintLetterhead";
import { businessFileName, setBusinessPresentation } from "../core/organization/presentation";

const auth = vi.hoisted(() => ({ user: null }));
vi.mock("../core/auth/AuthContext", () => ({ useAuth: () => auth }));

it("prints the business's logo, name and contacts", () => {
  auth.user = { organization: { name: "Lin Mart", logo_url: "/api/v1/tenancy/public/logos/a.png", phone: "0712 345678", email: "shop@example.com", address: "Moi Avenue,\n Nairobi" } };
  const { container } = render(<PrintLetterhead title="Stock received" />);
  expect(screen.getByText("Lin Mart")).toBeInTheDocument();
  expect(screen.getByText("0712 345678 · shop@example.com · Moi Avenue, Nairobi")).toBeInTheDocument();
  expect(screen.getByText("Stock received")).toBeInTheDocument();
  expect(container.querySelector("img.printLetterheadLogo")).not.toBeNull();
});

it("names downloads after the business", () => {
  setBusinessPresentation({ name: "Lin Mart", slug: "lin-mart" });
  expect(businessFileName("to-buy-2026-12-10.pdf")).toBe("lin-mart-to-buy-2026-12-10.pdf");
  setBusinessPresentation(null);
  expect(businessFileName("to-buy.pdf")).toBe("to-buy.pdf");
});
