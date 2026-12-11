import { act, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { Loading, PageLoader } from "./States";
import { SPLASH_BRAND_KEY, setBusinessPresentation } from "../core/organization/presentation";
import { requestStarted, resetPageLoad } from "../core/ui/pageLoad";

afterEach(() => { setBusinessPresentation(null); resetPageLoad(); vi.useRealTimers(); });

const page = (path, children = null) => render(<MemoryRouter initialEntries={[path]}><PageLoader />{children}</MemoryRouter>);

it("covers a workspace page until what it reads has arrived, then fades away", () => {
  vi.useFakeTimers();
  page("/admin/sales");
  const answered = requestStarted();
  act(() => { vi.advanceTimersByTime(1000); });
  expect(screen.getByRole("status")).toHaveAccessibleName("Opening DukaFlow");
  expect(document.querySelector(".heart")).toBeNull();
  act(() => { answered(); vi.advanceTimersByTime(200); });
  expect(screen.getByRole("status")).toHaveClass("loaderOut");
  act(() => { vi.advanceTimersByTime(300); });
  expect(screen.queryByRole("status")).toBeNull();
});

it("waits for every part still loading, and shows nothing on public pages", () => {
  vi.useFakeTimers();
  const { unmount } = page("/pricing");
  act(() => { vi.advanceTimersByTime(500); });
  expect(screen.queryByRole("status")).toBeNull();
  unmount();
  const view = page("/admin/stock", <Loading />);
  act(() => { vi.advanceTimersByTime(1000); });
  expect(screen.getByRole("status")).toBeInTheDocument();
  view.rerender(<MemoryRouter initialEntries={["/admin/stock"]}><PageLoader /></MemoryRouter>);
  act(() => { vi.advanceTimersByTime(200); });
  act(() => { vi.advanceTimersByTime(300); });
  expect(screen.queryByRole("status")).toBeNull();
});

it("shows the business's own logo inside a business and keeps it for the opening screen", () => {
  setBusinessPresentation({ name: "Lin Mart", logo_url: "/media/logo.png", logo_dark_url: "/media/logo-dark.png" });
  page("/admin/dashboard");
  expect(screen.getByRole("img", { name: "Lin Mart" })).toHaveAttribute("src", expect.stringContaining("/media/logo-dark.png"));
  expect(screen.queryByText("DukaFlow")).toBeNull();
  expect(JSON.parse(localStorage.getItem(SPLASH_BRAND_KEY))).toMatchObject({ name: "Lin Mart", initials: "LM" });
});

it("shows the business's initials and name when it has no logo, and forgets it when signed out", () => {
  setBusinessPresentation({ name: "Kiandas" });
  page("/admin/dashboard");
  expect(screen.getByText("KI")).toBeInTheDocument();
  expect(screen.getByText("Kiandas")).toBeInTheDocument();
  setBusinessPresentation(null);
  expect(localStorage.getItem(SPLASH_BRAND_KEY)).toBeNull();
});
