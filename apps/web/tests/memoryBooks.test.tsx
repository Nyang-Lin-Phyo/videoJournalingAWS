import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import CloudPreviewApp from "../src/cloud/CloudPreviewApp";
import { withoutHighlights } from "../src/cloud/JournalPageEditor";
import type { JournalPage } from "../src/cloud/analysisApi";

afterEach(() => {
  localStorage.removeItem("reverie-daily-collections-v1:local-cloud-preview");
});

describe("journal pages", () => {
  async function openWalkDay() {
    fireEvent.click(screen.getByRole("button", { name: "Journal history" }));
    fireEvent.click(await screen.findByRole("button", { name: /A walk after class/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Edit day" }));
    return await screen.findByRole("article", { name: "Journal page design canvas" });
  }

  it("opens a video's daily page and keeps its original transcript locked", async () => {
    render(<CloudPreviewApp onboarded />);
    const canvas = await openWalkDay();

    expect(within(canvas).getByRole("group", { name: "Original transcript box 1" })).toBeVisible();
    expect(within(canvas).getByText("Transcript locked")).toBeVisible();
    expect(within(canvas).queryByRole("textbox")).not.toBeInTheDocument();
    expect(screen.getByText(/1 recording combined/)).toBeVisible();

    fireEvent.click(screen.getByText("View original transcript"));
    expect(document.querySelector(".journal-source pre")).toHaveTextContent("[DEMO TRANSCRIPT]");
    expect(document.querySelector(".journal-source pre")).toHaveTextContent("I took a walk after class");
  });

  it("adds and rearranges personal text, saves a daily revision and reopens it", async () => {
    render(<CloudPreviewApp onboarded />);
    const canvas = await openWalkDay();

    fireEvent.click(within(canvas).getByRole("button", { name: /Add text box/ }));
    const note = within(canvas).getByRole("textbox", { name: "Added text 2" }) as HTMLTextAreaElement;
    fireEvent.change(note, { target: { value: "A small thought to remember." } });
    fireEvent.focus(note);
    const properties = screen.getByRole("complementary", { name: "Selected box properties" });
    expect(within(properties).getByRole("heading", { name: "Text box" })).toBeVisible();
    expect(within(canvas).queryByRole("button", { name: "More options" })).not.toBeInTheDocument();
    fireEvent.change(within(properties).getByRole("spinbutton", { name: "Width" }), { target: { value: "60" } });
    fireEvent.change(within(properties).getByRole("combobox", { name: "Paragraph style" }), { target: { value: "note" } });
    fireEvent.change(within(properties).getByRole("textbox", { name: "Box name" }), { target: { value: "Private thoughts" } });
    expect(within(properties).getByRole("textbox", { name: "Box name" })).toHaveValue("Private thoughts");
    expect(within(properties).getByRole("button", { name: "Reset angle" })).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Save page" }));

    expect(await screen.findByText("Page saved.")).toBeVisible();
    expect(screen.getByText(/REVISION 1/)).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "← Journal history" }));
    fireEvent.click(await screen.findByRole("button", { name: "Edit day" }));
    const reopened = await screen.findByRole("article", { name: "Journal page design canvas" });
    const savedNote = within(reopened).getByRole("textbox", { name: /Added text/ }) as HTMLTextAreaElement;
    expect(savedNote).toHaveValue("A small thought to remember.");
    expect(savedNote.closest(".journal-design-block")).toHaveClass("is-note");
    expect(savedNote.closest(".journal-design-block")).toHaveStyle({ width: "60%" });
    expect(within(reopened).getByText("Transcript locked")).toBeVisible();
    fireEvent.focus(savedNote);
    expect(screen.getByRole("textbox", { name: "Box name" })).toHaveValue("Private thoughts");
  });

  it("resets layout without deleting words, and keeps reset reversible until saved", async () => {
    render(<CloudPreviewApp onboarded />);
    const canvas = await openWalkDay();
    fireEvent.click(within(canvas).getByRole("button", { name: /Add text box/ }));
    const note = within(canvas).getByRole("textbox", { name: /Added text/ });
    fireEvent.change(note, { target: { value: "Keep this personal note." } });
    fireEvent.change(screen.getByRole("spinbutton", { name: "Width" }), { target: { value: "60" } });
    fireEvent.click(screen.getByRole("button", { name: "Save page" }));
    await screen.findByText("Page saved.");
    fireEvent.click(screen.getByRole("button", { name: "Reset layout" }));
    expect(within(canvas).getByRole("textbox", { name: /Added text/ })).toHaveValue("Keep this personal note.");
    expect(within(canvas).getByRole("textbox", { name: /Added text/ }).closest(".journal-design-block")).toHaveStyle({ width: "100%" });
    expect(within(canvas).getByText("Transcript locked")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Reset page" }));
    expect(within(canvas).getByRole("textbox", { name: /Added text/ }).closest(".journal-design-block")).toHaveStyle({ width: "60%" });
  });

  it("grows editable text to show every line without an inner scrollbar", async () => {
    render(<CloudPreviewApp onboarded />);
    const canvas = await openWalkDay();
    fireEvent.click(within(canvas).getByRole("button", { name: /Add text box/ }));
    const note = within(canvas).getByRole("textbox", { name: "Added text 2" }) as HTMLTextAreaElement;
    // JSDOM has no layout. Supply the content height a real browser would measure.
    let measurements = 0;
    Object.defineProperty(note, "scrollHeight", { configurable: true, get: () => {
      measurements += 1;
      return note.value.length > 80 ? 310 : 85;
    } });
    fireEvent.change(note, { target: { value: "A longer editable memory that should be fully visible. ".repeat(5) } });
    expect(note.style.height).toBe("310px");
    expect(note).toHaveClass("journal-editable-paragraph");
    expect(note).toHaveAttribute("wrap", "soft");
    const measuredAfterTyping = measurements;
    fireEvent.change(screen.getByRole("spinbutton", { name: "Width" }), { target: { value: "50" } });
    expect(measurements).toBeGreaterThan(measuredAfterTyping);
    const measuredAfterWidth = measurements;
    fireEvent.change(screen.getByRole("spinbutton", { name: "Text size" }), { target: { value: "24" } });
    expect(measurements).toBeGreaterThan(measuredAfterWidth);
    fireEvent.change(note, { target: { value: "Short note." } });
    expect(note.style.height).toBe("85px");
  });

  it("drags on one click, edits on double-click, and exits edit mode on an outside click", async () => {
    render(<CloudPreviewApp onboarded />);
    const canvas = await openWalkDay();
    fireEvent.click(within(canvas).getByRole("button", { name: /Add text box/ }));
    const note = within(canvas).getByRole("textbox", { name: "Added text 2" }) as HTMLTextAreaElement;
    const frame = within(canvas).getByRole("group", { name: "Added text box 2" });

    // New text boxes are immediately editable. The old extra drag grip is gone.
    expect(note).not.toHaveAttribute("readonly");
    expect(within(frame).queryByRole("button", { name: "Drag to move selected box" })).not.toBeInTheDocument();
    expect(within(frame).getByRole("button", { name: "Rotate text box" })).toBeVisible();
    fireEvent.change(note, { target: { value: "A note to position." } });

    // Clicking off the box ends editing; the first click back selects it for dragging.
    fireEvent.pointerDown(document.body, { pointerId: 2, button: 0 });
    expect(note).toHaveAttribute("readonly");
    fireEvent.click(frame);
    expect(note).toHaveAttribute("readonly");

    // A double-click explicitly enters text editing; no extra drag affordance.
    fireEvent.doubleClick(frame);
    expect(note).not.toHaveAttribute("readonly");
    fireEvent.change(note, { target: { value: "An edited note to position." } });
    expect(note).toHaveValue("An edited note to position.");
    fireEvent.pointerDown(document.body, { pointerId: 3, button: 0 });
    expect(note).toHaveAttribute("readonly");

    // The original transcript is never text-editable, even after a double-click.
    fireEvent.doubleClick(within(canvas).getByRole("group", { name: "Original transcript box 1" }));
    expect(within(canvas).getByRole("group", { name: "Original transcript box 1" })).toHaveTextContent("[DEMO TRANSCRIPT]");
  });

  it("shows the true selected private image in the local preview, not a placeholder", async () => {
    render(<CloudPreviewApp onboarded />);
    const canvas = await openWalkDay();
    const png = new File([new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10])], "private.png", { type: "image/png" });
    fireEvent.change(screen.getByLabelText("Add a private photo"), { target: { files: [png] } });
    await waitFor(() => {
      const photo = within(canvas).getByRole("img", { name: "Private journal photo" });
      expect(photo.getAttribute("src")).toMatch(/^data:image\/png;base64,/);
    });
  });

  it("shows numeric scrub controls only after selecting a box, and locks the original words", async () => {
    render(<CloudPreviewApp onboarded />);
    const canvas = await openWalkDay();
    const inspector = screen.getByRole("complementary", { name: "Selected box properties" });
    expect(within(inspector).queryByRole("spinbutton", { name: "Angle" })).not.toBeInTheDocument();
    fireEvent.click(within(canvas).getByRole("group", { name: "Original transcript box 1" }));
    expect(within(inspector).getByRole("spinbutton", { name: "Angle" })).toBeVisible();
    expect(within(inspector).getByText(/Original transcript wording is locked/)).toBeVisible();
    expect(within(inspector).queryByRole("button", { name: /Delete/ })).not.toBeInTheDocument();
    fireEvent.change(within(inspector).getByRole("spinbutton", { name: "Angle" }), { target: { value: "10" } });
    expect(within(canvas).getByRole("group", { name: "Original transcript box 1" })).toHaveStyle({ transform: "translate(0mm, 0mm) rotate(10deg)" });
    fireEvent.click(within(inspector).getByRole("button", { name: "Reset angle" }));
    expect(within(canvas).getByRole("group", { name: "Original transcript box 1" })).toHaveStyle({ transform: "translate(0mm, 0mm) rotate(0deg)" });
  });

  it("names boxes and reorders layers by hovering, independent of the transcript order", async () => {
    render(<CloudPreviewApp onboarded />);
    const canvas = await openWalkDay();
    fireEvent.click(within(canvas).getByRole("button", { name: /Add text box/ }));
    fireEvent.change(within(canvas).getByRole("textbox", { name: "Added text 2" }), { target: { value: "First note" } });
    fireEvent.click(within(canvas).getByRole("button", { name: /Add text box/ }));
    fireEvent.change(within(canvas).getByRole("textbox", { name: "Added text 3" }), { target: { value: "Second note" } });
    fireEvent.click(screen.getByRole("tab", { name: /Layers/ }));
    const layerList = screen.getByRole("list", { name: "Front-to-back layers" });
    const names = () => within(layerList).getAllByRole("textbox", { name: /Name layer/ }) as HTMLInputElement[];
    expect(names()).toHaveLength(3);
    fireEvent.change(names()[0], { target: { value: "Top note" } });
    fireEvent.change(names()[1], { target: { value: "Lower note" } });
    // Studio v6: the floating card follows the pointer; the other rows shift
    // as soon as its center crosses another row's center, before release.
    const rows = () => Array.from(layerList.querySelectorAll<HTMLLIElement>("li[data-layer-id]"));
    rows().forEach(row => {
      Object.defineProperty(row, "offsetTop", { configurable: true, get: () => rows().indexOf(row) * 54 });
      Object.defineProperty(row, "offsetHeight", { configurable: true, get: () => 46 });
      row.getBoundingClientRect = () => ({ top: rows().indexOf(row) * 54, bottom: rows().indexOf(row) * 54 + 46, left: 200, right: 480, width: 280, height: 46, x: 200, y: rows().indexOf(row) * 54, toJSON: () => ({}) });
    });
    const lowerRow = names()[1].closest("li")!;
    fireEvent.pointerDown(within(lowerRow).getByRole("button", { name: /Move Lower note layer/ }), { pointerId: 10, button: 0, clientY: 82 });
    fireEvent.pointerMove(layerList, { pointerId: 10, button: 0, clientY: 22 });
    expect(within(layerList).getAllByRole("textbox", { name: /Name layer/ })[0]).toHaveValue("Lower note");
    fireEvent.pointerUp(layerList, { pointerId: 10, button: 0, clientY: 22 });
    expect(names()[0]).toHaveValue("Lower note");
    expect(names()[1]).toHaveValue("Top note");
    fireEvent.click(screen.getByRole("button", { name: "Save page" }));
    expect(await screen.findByText("Page saved.")).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "← Journal history" }));
    fireEvent.click(await screen.findByRole("button", { name: "Edit day" }));
    fireEvent.click(await screen.findByRole("tab", { name: /Layers/ }));
    const reopened = screen.getByRole("list", { name: "Front-to-back layers" });
    expect(within(reopened).getAllByRole("textbox", { name: /Name layer/ })[0]).toHaveValue("Lower note");
  });

  it("shows the date range and PDF generation controls in local preview", () => {
    render(<CloudPreviewApp onboarded />);
    fireEvent.click(screen.getByRole("button", { name: "Journal history" }));
    expect(screen.queryByRole("button", { name: "Export PDF" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Memory books" }));
    fireEvent.change(screen.getByLabelText("Start date"), { target: { value: "2026-10-24" } });
    fireEvent.change(screen.getByLabelText("End date"), { target: { value: "2026-10-26" } });
    expect(screen.getByLabelText("Start date")).toHaveValue("2026-10-24");
    expect(screen.getByLabelText("End date")).toHaveValue("2026-10-26");
    expect(screen.getByRole("button", { name: "Generate PDF" })).toBeDisabled();
    expect(screen.queryByLabelText("Print template")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Previous books" })).not.toBeInTheDocument();
    const library = screen.getByRole("region", { name: "Your collections" });
    expect(within(library).getByText("Choose a collection to preview, download, or rename it.")).toBeVisible();
  });

  it("does not offer highlighting and keeps added text editable", async () => {
    render(<CloudPreviewApp onboarded />);
    const canvas = await openWalkDay();
    expect(screen.queryByLabelText("Highlight this page")).not.toBeInTheDocument();
    fireEvent.click(within(canvas).getByRole("button", { name: /Add text box/ }));
    const note = within(canvas).getByRole("textbox", { name: "Added text 2" });
    fireEvent.change(note, { target: { value: "echo echo" } });
    const inspector = screen.getByRole("complementary", { name: "Selected box properties" });
    expect(within(inspector).queryByRole("button", { name: /highlight/i })).not.toBeInTheDocument();
    expect(within(inspector).getByRole("button", { name: "Delete added text" })).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Save page" }));
    expect(await screen.findByText("Page saved.")).toBeVisible();
    expect(note).toHaveValue("echo echo");
  });

  it("strips all legacy highlight metadata without altering saved content or geometry", () => {
    const page: JournalPage = { journalId: "day", title: "Day", date: "2026-12-05", revision: 2, highlightPage: true, blocks: [
      { id: "source-a", kind: "text", width: "half", text: "Original words", source: true, highlight: "Original", highlightStart: 0, highlightEnd: 8, topMm: 30 },
      { id: "note", kind: "text", width: "wide", text: "Personal note", highlight: "note", rotation: 10 },
      { id: "photo", kind: "image", width: "wide", photoId: "p", caption: "My photo", highlight: true, topMm: 80, layer: 2 },
    ] };
    const clean = withoutHighlights(page);
    expect(clean).toEqual({ ...page, highlightPage: false, blocks: [
      { id: "source-a", kind: "text", width: "half", text: "Original words", source: true, topMm: 30 },
      { id: "note", kind: "text", width: "wide", text: "Personal note", rotation: 10 },
      { id: "photo", kind: "image", width: "wide", photoId: "p", caption: "My photo", topMm: 80, layer: 2 },
    ] });
    expect(page.highlightPage).toBe(true);
    expect(page.blocks[0].highlight).toBe("Original");
  });
});
