import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { CloudEnvironmentContext, type CloudEnvironment } from "../src/cloud/CloudEnvironment";
import { JournalPageBooks } from "../src/cloud/JournalPageBooks";

const first = { id: "book-first", title: "November memories", subtitle: "", theme: "Notebook", texture: "Plain", fontSize: 16,
  revision: 1, entries: [], dateStart: "2026-11-01", dateEnd: "2026-11-30" };
const second = { ...first, id: "book-second", title: "December memories", dateStart: "2026-12-01", dateEnd: "2026-12-02" };

function environment() {
  const services = {
    fetchMemoryBooks: vi.fn().mockResolvedValue([first, second]),
    fetchMemoryExportHistory: vi.fn().mockImplementation(async (_token: string, id: string) => id === first.id
      ? [{ revision: 1, status: "complete", created_at: "2026-11-30T00:00:00Z" }]
      : [{ revision: 1, status: "complete", created_at: "2026-12-02T00:00:00Z" }]),
    fetchMemoryExport: vi.fn().mockResolvedValue({ status: "complete", preview_url: "https://example.test/preview", download_url: "https://example.test/download" }),
    renameMemoryBook: vi.fn().mockImplementation(async (_token: string, id: string, title: string) => ({ ...(id === first.id ? first : second), title })),
    deleteMemoryBook: vi.fn().mockResolvedValue(undefined),
  };
  return { services, env: { userSub: "test", accessToken: "token", services } as unknown as CloudEnvironment };
}

describe("Memory Books collection UX", () => {
  it("shows scrollable collection choices and preview/download actions for the selected PDF", async () => {
    const { env } = environment();
    const { container } = render(<CloudEnvironmentContext.Provider value={env}><JournalPageBooks /></CloudEnvironmentContext.Provider>);
    expect(screen.queryByRole("combobox", { name: "Collection" })).not.toBeInTheDocument();
    await waitFor(() => expect(container.querySelector(".memory-collection-list")).toBeInTheDocument());
    const secondButton = await screen.findByRole("button", { name: /December memories/ });
    fireEvent.click(secondButton);
    await waitFor(() => expect(secondButton).toHaveAttribute("aria-pressed", "true"));
    const preview = await screen.findByRole("link", { name: /Preview PDF/ });
    expect(preview).toHaveAttribute("href", "https://example.test/preview");
    expect(screen.getByRole("link", { name: /Download PDF/ })).toHaveAttribute("href", "https://example.test/download");
    expect(screen.queryByRole("button", { name: "Delete PDF" })).not.toBeInTheDocument();
    expect(screen.queryByText(/Open PDF revision/)).not.toBeInTheDocument();
  });

  it("renames a collection without editing its pages and keeps only one delete action", async () => {
    const { services, env } = environment();
    render(<CloudEnvironmentContext.Provider value={env}><JournalPageBooks /></CloudEnvironmentContext.Provider>);
    await screen.findByRole("button", { name: /November memories/ });
    fireEvent.click(screen.getByRole("button", { name: "Rename collection" }));
    fireEvent.change(screen.getByLabelText("Collection name"), { target: { value: "A little book of memories" } });
    fireEvent.click(screen.getByRole("button", { name: "Save name" }));
    await waitFor(() => expect(services.renameMemoryBook).toHaveBeenCalledWith("token", first.id, "A little book of memories"));
    expect(await screen.findByRole("button", { name: /A little book of memories/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Delete collection" }));
    expect(screen.getByRole("alertdialog")).toHaveTextContent(/original journals and pages will stay/i);
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(services.deleteMemoryBook).not.toHaveBeenCalled();
  });
});
