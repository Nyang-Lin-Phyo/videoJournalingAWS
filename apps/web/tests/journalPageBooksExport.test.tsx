import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { CloudEnvironmentContext, type CloudEnvironment } from "../src/cloud/CloudEnvironment";
import { JournalPageBooks } from "../src/cloud/JournalPageBooks";

describe("journal page PDF generation", () => {
  it("waits for ready state and offers preview and optional download without auto-clicking", async () => {
    const book = { id: "book-1", title: "Journal pages", subtitle: "", theme: "Notebook", texture: "Plain", fontSize: 16, revision: 0 };
    const services = {
      fetchMemoryBooks: vi.fn().mockResolvedValue([]),
      fetchMemoryExportHistory: vi.fn().mockResolvedValue([]),
      fetchJournalsInRange: vi.fn().mockResolvedValue([{ upload_id: "journal-1", title: "A day", created_at: "2026-10-24T12:00:00Z", status: "completed", page_available: true }]),
      saveMemoryBook: vi.fn().mockResolvedValue(book),
      startMemoryExport: vi.fn().mockResolvedValue({ book_id: book.id, revision: 1, status: "queued" }),
      fetchMemoryExport: vi.fn().mockResolvedValue({ status: "complete", preview_url: "https://example.test/preview", download_url: "https://example.test/download" }),
    };
    const environment = { userSub: "test-user", accessToken: "token", services } as unknown as CloudEnvironment;
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, "click");
    render(<CloudEnvironmentContext.Provider value={environment}><JournalPageBooks/></CloudEnvironmentContext.Provider>);
    fireEvent.change(await screen.findByLabelText("Start date"), { target: { value: "2026-10-24" } });
    fireEvent.change(screen.getByLabelText("End date"), { target: { value: "2026-10-24" } });
    fireEvent.click(screen.getByRole("button", { name: "Generate PDF" }));

    const preview = await screen.findByRole("link", { name: "Preview PDF" });
    const download = screen.getByRole("link", { name: "Download PDF" });
    expect(preview).toHaveAttribute("href", "https://example.test/preview");
    expect(preview).toHaveAttribute("target", "_blank");
    expect(download).toHaveAttribute("href", "https://example.test/download");
    expect(clickSpy).not.toHaveBeenCalled();
    expect(services.startMemoryExport).toHaveBeenCalledOnce();
    clickSpy.mockRestore();
  });
});
