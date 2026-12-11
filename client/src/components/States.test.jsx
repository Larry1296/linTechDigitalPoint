import { render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";
import { Loading } from "./States";
import { SPLASH_BRAND_KEY, setBusinessPresentation } from "../core/organization/presentation";

afterEach(() => setBusinessPresentation(null));

it("shows DukaFlow outside a business, with the loading bar and no heart", () => {
  const { container } = render(<Loading />);
  expect(screen.getByRole("status")).toHaveAccessibleName("Opening DukaFlow");
  expect(container.querySelector(".splashBar")).not.toBeNull();
  expect(container.querySelector(".heart")).toBeNull();
});

it("shows the business's own logo inside a business and keeps it for the opening screen", () => {
  setBusinessPresentation({ name: "Lin Mart", logo_url: "/media/logo.png", logo_dark_url: "/media/logo-dark.png" });
  render(<Loading />);
  expect(screen.getByRole("img", { name: "Lin Mart" })).toHaveAttribute("src", expect.stringContaining("/media/logo-dark.png"));
  expect(screen.queryByText("DukaFlow")).toBeNull();
  expect(JSON.parse(localStorage.getItem(SPLASH_BRAND_KEY))).toMatchObject({ name: "Lin Mart", initials: "LM" });
});

it("shows the business's initials and name when it has no logo, and forgets it when signed out", () => {
  setBusinessPresentation({ name: "Kiandas" });
  render(<Loading />);
  expect(screen.getByText("KI")).toBeInTheDocument();
  expect(screen.getByText("Kiandas")).toBeInTheDocument();
  setBusinessPresentation(null);
  expect(localStorage.getItem(SPLASH_BRAND_KEY)).toBeNull();
});
