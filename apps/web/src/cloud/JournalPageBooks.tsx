import { useEffect, useState } from "react";
import { useCloudEnvironment } from "./CloudEnvironment";
import type { MemoryBookRecord, MemoryExportHistoryItem } from "./analysisApi";

type ExportSelection = { bookId: string; revision: number; downloadWhenReady: boolean };

export function JournalPageBooks() {
  const { accessToken, services, isPreview } = useCloudEnvironment();
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [books, setBooks] = useState<MemoryBookRecord[]>([]);
  const [historyBook, setHistoryBook] = useState("");
  const [history, setHistory] = useState<MemoryExportHistoryItem[]>([]);
  const [historyError, setHistoryError] = useState("");
  const [loadingBooks, setLoadingBooks] = useState(true);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [selection, setSelection] = useState<ExportSelection | null>(null);
  const [links, setLinks] = useState<{ download_url: string; preview_url?: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    setLoadingBooks(true);
    setHistoryError("");
    void services.fetchMemoryBooks(accessToken).then(items => {
      if (!active) return;
      setBooks(items);
      setHistoryBook(current => current || items[0]?.id || "");
    }).catch(e => { if (active) setHistoryError(e.message); })
      .finally(() => { if (active) setLoadingBooks(false); });
    return () => { active = false; };
  }, [accessToken, services]);

  useEffect(() => {
    setHistory([]);
    if (!historyBook || isPreview) { setLoadingHistory(false); return; }
    setHistoryError("");
    setLoadingHistory(true);
    let active = true;
    void services.fetchMemoryExportHistory(accessToken, historyBook)
      .then(items => { if (active) setHistory(items); })
      .catch(e => { if (active) setHistoryError(e.message); })
      .finally(() => { if (active) setLoadingHistory(false); });
    return () => { active = false; };
  }, [accessToken, historyBook, isPreview, services]);

  useEffect(() => {
    if (!selection) return;
    let active = true;
    let timer: number | undefined;
    const { bookId, revision, downloadWhenReady } = selection;
    async function check() {
      try {
        const result = await services.fetchMemoryExport(accessToken, bookId, revision);
        if (!active) return;
        if (result.status === "queued" || result.status === "rendering") {
          timer = window.setTimeout(() => void check(), 3500);
          return;
        }
        setHistory(items => items.map(item => item.revision === revision ? { ...item, status: result.status } : item));
        if (!result.download_url) throw new Error("The PDF could not be prepared. Try downloading again.");
        setLinks({ download_url: result.download_url, preview_url: result.preview_url });
        if (downloadWhenReady) {
          const download = document.createElement("a");
          download.href = result.download_url;
          download.click();
        }
        setBusy(false);
      } catch (e) {
        if (!active) return;
        setError(e instanceof Error ? e.message : "Unable to retrieve the PDF.");
        setBusy(false);
      }
    }
    void check();
    return () => { active = false; window.clearTimeout(timer); };
  }, [accessToken, selection, services]);

  async function downloadBook() {
    if (!start || !end || start > end || busy) return;
    const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
    setBusy(true);
    setError("");
    setLinks(null);
    setSelection(null);
    try {
      const journals = await services.fetchJournalsInRange(accessToken, start, end, timezone);
      const entries = journals.filter(item => item.page_available ?? item.status === "completed").map(journal => ({ id: journal.upload_id, title: journal.title, date: journal.created_at, included: true }));
      if (!entries.length) throw new Error("No saved journal pages in this date range.");
      const book = await services.saveMemoryBook(accessToken, {
        id: crypto.randomUUID(), title: start === end ? `Journal pages · ${start}` : `Journal pages · ${start} to ${end}`,
        subtitle: "", contentMode: "journal-pages", savedDaysOnly: true, templateId: "notebook-v1",
        theme: "Notebook", texture: "Plain", fontSize: 16, revision: 0,
        dateStart: start, dateEnd: end, timezone, entries,
      });
      const job = await services.startMemoryExport(accessToken, book.id);
      setBooks(items => [book, ...items]);
      setHistoryBook(book.id);
      setSelection({ bookId: book.id, revision: job.revision, downloadWhenReady: true });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unable to prepare the PDF.");
      setBusy(false);
    }
  }

  async function deletePdf(revision: number) {
    if (busy || !historyBook || !window.confirm(`Delete PDF revision ${revision}?`)) return;
    setBusy(true);
    setError("");
    try {
      await services.deleteMemoryExport(accessToken, historyBook, revision);
      setHistory(items => items.filter(item => item.revision !== revision));
      if (selection?.bookId === historyBook && selection.revision === revision) {
        setSelection(null);
        setLinks(null);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unable to delete this PDF.");
    } finally {
      setBusy(false);
    }
  }

  async function deleteCollection() {
    const book = books.find(item => item.id === historyBook);
    if (!book || !window.confirm(`Delete "${book.title}"?`)) return;
    setBusy(true);
    setError("");
    try {
      await services.deleteMemoryBook(accessToken, book.id);
      const remaining = books.filter(item => item.id !== book.id);
      setBooks(remaining);
      setHistoryBook(remaining[0]?.id ?? "");
      setSelection(null);
      setLinks(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unable to delete this collection.");
    } finally {
      setBusy(false);
    }
  }

  return <section className="journal-page-books">
    <header className="memory-head">
      <h1>Memory books</h1>
    </header>
    <form onSubmit={event => { event.preventDefault(); void downloadBook(); }}>
      <div className="memory-actions">
        <label>Start date <input required type="date" value={start} max={end || undefined} disabled={busy} onChange={e => { setStart(e.target.value); setLinks(null); setError(""); }}/></label>
        <label>End date <input required type="date" value={end} min={start || undefined} disabled={busy} onChange={e => { setEnd(e.target.value); setLinks(null); setError(""); }}/></label>
        <button className="button" disabled={busy || isPreview || !start || !end || start > end}>Download PDF</button>
      </div>
    </form>
    {isPreview && <p>PDF downloads are available in the connected app.</p>}
    {busy && <p role="status">Preparing PDF…</p>}
    {error && <p role="alert">{error}</p>}
    {links && <div className="memory-actions">
      {links.preview_url && <a href={links.preview_url} target="_blank" rel="noreferrer">Preview PDF</a>}
      <a href={links.download_url}>Download PDF</a>
    </div>}
    <section className="journal-export-history" aria-label="Saved PDFs">
      <h2>Saved PDFs</h2>
      {historyError && <p role="alert">{historyError}</p>}
      {isPreview
        ? <p>Saved PDFs are available in the connected app.</p>
        : (loadingBooks || loadingHistory) && <p role="status">Loading saved PDFs…</p>}
      {!isPreview && !loadingBooks && !loadingHistory && !historyError && history.length === 0 &&
        <p>{books.length ? "No PDFs saved for this collection yet." : "No saved PDFs yet. Download a book to add it here."}</p>}
      {!isPreview && books.length > 0 && <>
        <label>Collection <select disabled={busy} value={historyBook} onChange={e => { setHistoryBook(e.target.value); setLinks(null); }}>
          {books.map(book => <option key={book.id} value={book.id}>{book.title}</option>)}
        </select></label>
        <button type="button" className="button button-secondary" disabled={busy} onClick={() => void deleteCollection()}>Delete collection</button>
        {history.map(item => <div className="memory-actions" key={item.revision}>
          <button className="button button-secondary" disabled={busy || loadingHistory || item.status === "failed"} onClick={() => {
            setBusy(true); setError(""); setLinks(null);
            setSelection({ bookId: historyBook, revision: item.revision, downloadWhenReady: false });
          }}>Open PDF revision {item.revision} ({item.status})</button>
          {item.status === "complete" && <button type="button" className="button button-secondary" disabled={busy || loadingHistory}
            aria-label={`Delete PDF revision ${item.revision}`} onClick={() => void deletePdf(item.revision)}>Delete PDF</button>}
        </div>)}
      </>}
    </section>
  </section>;
}
