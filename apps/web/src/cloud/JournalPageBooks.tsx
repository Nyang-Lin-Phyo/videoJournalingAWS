import { useEffect, useMemo, useState } from "react";
import { Icon } from "../components/Icon";
import "./memory-books.css";
import { useCloudEnvironment } from "./CloudEnvironment";
import type { MemoryBookRecord, MemoryExportHistoryItem } from "./analysisApi";

type ActiveExport = { bookId: string; revision: number };
type SignedLinks = ActiveExport & { download_url: string; preview_url?: string };

function readableDate(value?: string) {
  if (!value) return "Date not set";
  const date = /^\d{4}-\d{2}-\d{2}$/.test(value) ? new Date(`${value}T12:00:00Z`) : new Date(value);
  return Number.isNaN(date.getTime()) ? value : new Intl.DateTimeFormat("en-US", {
    month: "short", day: "numeric", year: "numeric", timeZone: "UTC",
  }).format(date);
}

function dateRange(book: MemoryBookRecord) {
  if (!book.dateStart && !book.dateEnd) return "Saved collection";
  if (book.dateStart === book.dateEnd || !book.dateEnd) return readableDate(book.dateStart);
  return `${readableDate(book.dateStart)} – ${readableDate(book.dateEnd)}`;
}

export function JournalPageBooks() {
  const { accessToken, services, isPreview } = useCloudEnvironment();
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [books, setBooks] = useState<MemoryBookRecord[]>([]);
  const [selectedBookId, setSelectedBookId] = useState("");
  const [search, setSearch] = useState("");
  const [history, setHistory] = useState<MemoryExportHistoryItem[]>([]);
  const [activeExport, setActiveExport] = useState<ActiveExport | null>(null);
  const [links, setLinks] = useState<SignedLinks | null>(null);
  const [loadingBooks, setLoadingBooks] = useState(true);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [savingName, setSavingName] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [editingName, setEditingName] = useState(false);
  const [draftName, setDraftName] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [error, setError] = useState("");

  const selectedBook = books.find(book => book.id === selectedBookId) ?? null;
  const visibleBooks = useMemo(() => books.filter(book =>
    book.title.toLocaleLowerCase().includes(search.trim().toLocaleLowerCase())), [books, search]);
  const readyExport = history.find(item => item.status === "complete");
  const latestExport = history[0];
  const displayedLinks = links?.bookId === selectedBookId && links.revision === readyExport?.revision ? links : null;
  const preparing = latestExport?.status === "queued" || latestExport?.status === "rendering";
  const isBusy = generating || savingName || deleting;

  useEffect(() => {
    let active = true;
    setLoadingBooks(true);
    void services.fetchMemoryBooks(accessToken).then(items => {
      if (!active) return;
      setBooks(items);
      setSelectedBookId(current => items.some(item => item.id === current) ? current : items[0]?.id ?? "");
    }).catch(e => { if (active) setError(e instanceof Error ? e.message : "Unable to load collections."); })
      .finally(() => { if (active) setLoadingBooks(false); });
    return () => { active = false; };
  }, [accessToken, services]);

  useEffect(() => {
    if (!selectedBookId || isPreview) { setLoadingHistory(false); return; }
    let active = true;
    setLoadingHistory(true);
    void services.fetchMemoryExportHistory(accessToken, selectedBookId).then(items => {
      if (!active) return;
      const sorted = [...items].sort((a, b) => b.revision - a.revision);
      if (sorted.length) setHistory(sorted);
      const preferred = sorted.find(item => item.status === "complete") ?? sorted[0];
      if (preferred) setActiveExport({ bookId: selectedBookId, revision: preferred.revision });
    }).catch(e => { if (active) setError(e instanceof Error ? e.message : "Unable to load the PDFs."); })
      .finally(() => { if (active) setLoadingHistory(false); });
    return () => { active = false; };
  }, [accessToken, selectedBookId, isPreview, services]);

  // Poll only the export belonging to the selected collection. A successful result supplies
  // owner-scoped, short-lived links; no raw S3 object URL is stored in the UI.
  useEffect(() => {
    if (!activeExport || activeExport.bookId !== selectedBookId || isPreview) return;
    let active = true;
    let timer: number | undefined;
    async function check() {
      if (!activeExport) return;
      try {
        const result = await services.fetchMemoryExport(accessToken, activeExport.bookId, activeExport.revision);
        if (!active) return;
        setHistory(items => items.map(item => item.revision === activeExport.revision ? { ...item, status: result.status } : item));
        if (result.status === "queued" || result.status === "rendering") {
          timer = window.setTimeout(() => void check(), 3500);
        } else if (result.status === "complete" && result.download_url) {
          setLinks({ ...activeExport, download_url: result.download_url, preview_url: result.preview_url });
          // Presigned URLs expire after five minutes; renew them for an open collection.
          timer = window.setTimeout(() => void check(), 240000);
        } else if (result.status === "failed") {
          setError("This PDF could not be generated. Your collection is still saved. If a journal box extends outside its page, reopen that journal, adjust the box, save, and create a new collection.");
        }
      } catch (e) {
        if (active) setError(e instanceof Error ? e.message : "Unable to open the PDF.");
      }
    }
    void check();
    return () => { active = false; if (timer) window.clearTimeout(timer); };
  }, [accessToken, activeExport, isPreview, selectedBookId, services]);

  // If a newer revision is generating, show the most recent completed PDF, when available.
  useEffect(() => {
    if (!selectedBookId || isPreview || !readyExport) return;
    if (activeExport?.bookId !== selectedBookId || activeExport.revision !== readyExport.revision) {
      setActiveExport({ bookId: selectedBookId, revision: readyExport.revision });
    }
  }, [selectedBookId, readyExport?.revision, activeExport, isPreview]);

  // Keep an in-progress newer revision updated even while an older PDF stays accessible.
  useEffect(() => {
    if (!selectedBookId || !latestExport || !preparing || isPreview ||
        activeExport?.revision === latestExport.revision) return;
    let active = true;
    let timer: number | undefined;
    const revision = latestExport.revision;
    async function checkPending() {
      try {
        const result = await services.fetchMemoryExport(accessToken, selectedBookId, revision);
        if (!active) return;
        setHistory(items => items.map(item => item.revision === revision ? { ...item, status: result.status } : item));
        if (result.status === "queued" || result.status === "rendering") {
          timer = window.setTimeout(() => void checkPending(), 3500);
        }
      } catch { /* The existing completed PDF remains available. */ }
    }
    void checkPending();
    return () => { active = false; if (timer) window.clearTimeout(timer); };
  }, [accessToken, activeExport?.revision, isPreview, latestExport?.revision, preparing, selectedBookId, services]);

  function selectBook(book: MemoryBookRecord) {
    if (book.id !== selectedBookId) { setHistory([]); setLinks(null); setActiveExport(null); }
    setSelectedBookId(book.id);
    setEditingName(false);
    setConfirmDelete(false);
    setDraftName(book.title);
    setError("");
  }

  async function generatePdf() {
    if (!start || !end || start > end || isBusy || isPreview) return;
    const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
    setGenerating(true);
    setError("");
    try {
      const journals = await services.fetchJournalsInRange(accessToken, start, end, timezone);
      const entries = journals.filter(item => item.page_available ?? item.status === "completed")
        .map(journal => ({ id: journal.upload_id, title: journal.title, date: journal.created_at, included: true }));
      if (!entries.length) throw new Error("No journal pages are available for the selected dates.");
      const saved = await services.saveMemoryBook(accessToken, {
        id: crypto.randomUUID(),
        title: start === end ? `Journal pages · ${start}` : `Journal pages · ${start} to ${end}`,
        subtitle: "", contentMode: "journal-pages", savedDaysOnly: true, templateId: "notebook-v1",
        theme: "Notebook", texture: "Plain", fontSize: 16, revision: 0,
        dateStart: start, dateEnd: end, timezone, entries,
      });
      const job = await services.startMemoryExport(accessToken, saved.id);
      setBooks(items => [saved, ...items]);
      setSelectedBookId(saved.id);
      setSearch("");
      setHistory([{ revision: job.revision, status: job.status, created_at: new Date().toISOString() }]);
      setActiveExport({ bookId: saved.id, revision: job.revision });
      setLinks(null);
      setEditingName(false);
      setConfirmDelete(false);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unable to generate this PDF.");
    } finally {
      setGenerating(false);
    }
  }

  async function renameCollection() {
    if (!selectedBook || savingName || isPreview) return;
    const next = draftName.trim();
    if (!next || next.length > 120) { setError("Choose a name between 1 and 120 characters."); return; }
    if (next === selectedBook.title) { setEditingName(false); return; }
    setSavingName(true);
    setError("");
    try {
      const renamed = await services.renameMemoryBook(accessToken, selectedBook.id, next);
      setBooks(items => items.map(item => item.id === renamed.id ? { ...item, ...renamed } : item));
      setEditingName(false);
      // The PDF remains the same; refresh its signed link so downloads get the new filename.
      setLinks(null);
      if (readyExport) {
        try {
          const result = await services.fetchMemoryExport(accessToken, selectedBook.id, readyExport.revision);
          if (result.status === "complete" && result.download_url) {
            setLinks({ bookId: selectedBook.id, revision: readyExport.revision, download_url: result.download_url, preview_url: result.preview_url });
          }
        } catch {
          setError("Collection renamed. Select another collection and come back to refresh its PDF link.");
        }
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unable to rename this collection.");
    } finally {
      setSavingName(false);
    }
  }

  async function deleteCollection() {
    if (!selectedBook || deleting || isPreview) return;
    setDeleting(true);
    setError("");
    try {
      await services.deleteMemoryBook(accessToken, selectedBook.id);
      const remaining = books.filter(book => book.id !== selectedBook.id);
      setBooks(remaining);
      setSelectedBookId(remaining[0]?.id ?? "");
      setHistory([]);
      setLinks(null);
      setConfirmDelete(false);
      setEditingName(false);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unable to delete this collection.");
    } finally {
      setDeleting(false);
    }
  }

  return <section className="journal-page-books">
    <header className="memory-head">
      <p className="eyebrow">YOUR JOURNAL, YOUR KEEPSAKES</p>
      <h1>Memory books</h1>
      <p>Turn the pages you've saved into a book to revisit whenever you like.</p>
    </header>

    <section className="memory-create-card" aria-labelledby="memory-create-heading">
      <div className="memory-section-heading">
        <div><span className="memory-step">01</span><h2 id="memory-create-heading">Create a new book</h2></div>
        <p>Choose the days you'd like to include. Your journal pages are never changed.</p>
      </div>
      <form onSubmit={event => { event.preventDefault(); void generatePdf(); }} className="memory-create-form">
        <label className="memory-field">From<input required type="date" aria-label="Start date" value={start} max={end || undefined} disabled={isBusy || isPreview} onChange={event => setStart(event.target.value)} /></label>
        <label className="memory-field">To<input required type="date" aria-label="End date" value={end} min={start || undefined} disabled={isBusy || isPreview} onChange={event => setEnd(event.target.value)} /></label>
        <button type="submit" className="button button-primary memory-generate" disabled={isBusy || isPreview || !start || !end || start > end}>
          <Icon name="plus" size={17}/>{generating ? "Creating…" : "Generate PDF"}
        </button>
      </form>
      {isPreview && <p className="memory-hint">PDF creation is available when you're signed in.</p>}
    </section>

    <section className="memory-library" aria-labelledby="memory-library-heading">
      <div className="memory-library-intro">
        <div><span className="memory-step">02</span><h2 id="memory-library-heading">Your collections</h2></div>
        <p>Choose a collection to preview, download, or rename it.</p>
      </div>
      {error && <p role="alert" className="memory-error">{error}</p>}
      {loadingBooks ? <p role="status" className="memory-hint">Loading your collections…</p> : books.length === 0 ?
        <div className="memory-empty"><Icon name="book" size={32}/><h3>No memory books yet</h3><p>Pick a date range above to create your first collection.</p></div>
        : <div className="memory-library-layout">
          <div className="memory-collection-pane">
            <div className="memory-collection-bar"><h3>Saved collections <span>{books.length}</span></h3></div>
            {books.length > 5 && <label className="memory-search">Find a collection<input type="search" value={search} placeholder="Search by name…" onChange={e => setSearch(e.target.value)} /></label>}
            <div className="memory-collection-list" role="group" aria-label="Saved collections">
              {visibleBooks.map(book => <button type="button" key={book.id} className={`memory-collection-item${selectedBookId === book.id ? " is-selected" : ""}`}
                aria-pressed={selectedBookId === book.id} onClick={() => selectBook(book)}>
                <span className="memory-book-icon"><Icon name="book" size={19}/></span>
                <span className="memory-collection-copy"><strong>{book.title}</strong><small>{dateRange(book)}</small></span>
                <span className="memory-collection-arrow" aria-hidden="true">›</span>
              </button>)}
              {visibleBooks.length === 0 && <p className="memory-hint">No collections match your search.</p>}
            </div>
          </div>
          {selectedBook && <article className="memory-detail" aria-label="Selected collection">
            <p className="eyebrow">SELECTED COLLECTION</p>
            {editingName ? <form className="memory-rename-form" onSubmit={event => { event.preventDefault(); void renameCollection(); }}>
              <label htmlFor="memory-collection-title">Collection name</label>
              <input id="memory-collection-title" autoFocus required maxLength={120} value={draftName} disabled={savingName} onChange={event => setDraftName(event.target.value)} />
              <div className="memory-detail-actions"><button className="button button-primary" disabled={savingName || !draftName.trim()}>Save name</button><button type="button" className="button button-secondary" onClick={() => setEditingName(false)}>Cancel</button></div>
            </form> : <><h3>{selectedBook.title}</h3><p className="memory-date-range">{dateRange(selectedBook)}</p></>}
            <div className="memory-status-row" role="status">
              <span className={`memory-status-dot${readyExport ? " is-ready" : preparing ? " is-pending" : ""}`}/>
              {loadingHistory ? "Checking saved PDF…" : readyExport ? "PDF ready to view" : preparing ? "Creating your PDF…" : latestExport?.status === "failed" ? "PDF generation failed" : "No PDF generated yet"}
            </div>
            <div className="memory-detail-actions memory-download-actions">
              {displayedLinks?.preview_url ? <a className="button button-primary" href={displayedLinks.preview_url} target="_blank" rel="noopener noreferrer"><Icon name="book" size={17}/>Preview PDF</a>
                : <button className="button button-primary" type="button" disabled><Icon name="book" size={17}/>Preview PDF</button>}
              {displayedLinks ? <a className="button button-secondary" href={displayedLinks.download_url} download><Icon name="upload" size={16}/>Download PDF</a>
                : <button className="button button-secondary" type="button" disabled><Icon name="upload" size={16}/>Download PDF</button>}
            </div>
            {!editingName && <div className="memory-manage-actions">
              <button type="button" className="memory-text-action" disabled={isBusy || isPreview} onClick={() => { setDraftName(selectedBook.title); setConfirmDelete(false); setEditingName(true); }}>Rename collection</button>
              <span aria-hidden="true" className="memory-manage-separator">·</span>
              <button type="button" className="memory-text-action is-danger" disabled={isBusy || isPreview} onClick={() => setConfirmDelete(true)}>Delete collection</button>
            </div>}
            {confirmDelete && <div className="memory-delete-confirm" role="alertdialog" aria-label="Delete collection confirmation" aria-describedby="memory-delete-description">
              <strong>Delete this collection?</strong>
              <p id="memory-delete-description">Its saved PDFs will be permanently removed. Your original journals and pages will stay.</p>
              <div className="memory-detail-actions"><button type="button" className="button button-danger" disabled={deleting} onClick={() => void deleteCollection()}>{deleting ? "Deleting…" : "Yes, delete"}</button><button type="button" className="button button-secondary" disabled={deleting} onClick={() => setConfirmDelete(false)}>Cancel</button></div>
            </div>}
            <p className="memory-detail-note">Collections are read-only after creation. Renaming changes the PDF download filename, not the pages inside.</p>
          </article>}
        </div>}
    </section>
  </section>;
}
