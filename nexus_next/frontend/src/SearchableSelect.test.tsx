// @vitest-environment jsdom
import { afterEach, describe, expect, it } from "vitest";
import { useState } from "react";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import { SearchableMultiSelect, SearchableSelect, type SearchableOption } from "./SearchableSelect";
const options: SearchableOption[] = [
  { value: "1", label: "أحمد محمد", description: "EMP-001" },
  { value: "2", label: "محمود علي", description: "EMP-002" },
  { value: "3", label: "محمد حسن", description: "EMP-003" },
];
afterEach(cleanup);
describe("SearchableSelect", () => {
  it("filters Arabic names and employee codes and selects a result", () => {
    const changes: string[] = [];
    render(<SearchableSelect options={options} value="" onChange={value => changes.push(value)} placeholder="اختر الموظف" />);
    fireEvent.click(screen.getByRole("combobox", { name: "اختر الموظف" }));
    fireEvent.change(screen.getByRole("searchbox", { name: "ابحث داخل القائمة" }), { target: { value: "احمد" } });
    fireEvent.click(screen.getByRole("option", { name: /أحمد محمد/ }));
    expect(changes).toEqual(["1"]);
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });
  it("supports keyboard navigation and closes on Escape", () => {
    render(<SearchableSelect options={options} value="" onChange={() => {}} />);
    fireEvent.click(screen.getByRole("combobox"));
    const search = screen.getByRole("searchbox");
    fireEvent.keyDown(search, { key: "ArrowDown" });
    fireEvent.keyDown(search, { key: "Enter" });
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("combobox"));
    fireEvent.keyDown(screen.getByRole("searchbox"), { key: "Escape" });
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });
});
describe("SearchableMultiSelect", () => {
  it("toggles multiple employees and displays the selected count", () => {
    const changes: string[][] = [];
    function Harness() {
      const [values, setValues] = useState<string[]>([]);
      return <SearchableMultiSelect options={options} values={values} onChange={next => { changes.push(next); setValues(next); }} />;
    }
    render(<Harness />);
    fireEvent.click(screen.getByRole("combobox"));
    const list = screen.getByRole("listbox");
    fireEvent.click(within(list).getByRole("option", { name: /أحمد محمد/ }));
    fireEvent.click(within(list).getByRole("option", { name: /محمود علي/ }));
    expect(screen.getByRole("combobox")).toHaveTextContent("2 موظف محدد");
    expect(changes.at(-1)).toEqual(["1", "2"]);
  });
});
