
import { useEffect, useRef, useState } from "react";
import { ErrorNotice } from "../components/Feedback";
import { Icon } from "../components/Icon";
import { VideoPreview } from "../components/VideoPreview";
import { fileSize, validateVideo } from "../api/validation";
import type { AnalysisResult } from "./analysisApi";
import { useCloudEnvironment } from "./CloudEnvironment";
import { ReflectionPanel } from "./ReflectionPanel";
import { TranscriptPanel } from "../components/TranscriptPanel";
import { RecordVideoDialog } from "./RecordVideoDialog";

type Result = {
  upload_id: string;
  object_key: string;
};

export function CloudIngestPage({
  onUploaded,
  onOpenPage,
  active = true,
}: {
  onUploaded?: () => void;
  onOpenPage?: (createdAt: string) => void;
  active?: boolean;
}) {
  const { userSub, accessToken, services } = useCloudEnvironment();
  const { fetchAnalysis, uploadMp4 } = services;
  const storageKey = `reverie_last_upload_${userSub}`;

  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");

  const [activeUploadId, setActiveUploadId] = useState<string | null>(
    () => {
      try {
        return window.localStorage.getItem(storageKey);
      } catch {
        return null;
      }
    }
  );

  const [analysisResult, setAnalysisResult] =
    useState<AnalysisResult | null>(null);
  const [analysisError, setAnalysisError] = useState<string | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<Result | null>(null);
  const [dragging, setDragging] = useState(false);
  const [recordDialogOpen, setRecordDialogOpen] = useState(false);
  const [stage, setStage] =
    useState<"signing" | "uploading" | null>(null);
  const [progress, setProgress] = useState(0);

  const busy = useRef(false);
  const controller = useRef<AbortController | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const previewRef = useRef<string | null>(null);


  useEffect(() => {
    return () => {
      controller.current?.abort();

      if (previewRef.current) {
        URL.revokeObjectURL(previewRef.current);
      }
    };
  }, []);

  useEffect(() => {
    if (!activeUploadId) return;

    const controller = new AbortController();
    let finished = false;

    async function check() {
      try {
        const updated = await fetchAnalysis(
          activeUploadId!,
          accessToken,
          controller.signal
        );

        if (controller.signal.aborted) return;

        setAnalysisResult(updated);
        setAnalysisError(null);

        if (
          updated.status === "completed" ||
          updated.status === "failed"
        ) {
          finished = true;
        }
      } catch (error) {
        if (!controller.signal.aborted) {
          const message =
            error instanceof Error
              ? error.message
              : "Results polling failed.";

          // A previously saved entry may have been deleted.
          if (message.includes("HTTP 404")) {
            try {
              window.localStorage.removeItem(storageKey);
            } catch {
              // Optional storage.
            }

            setActiveUploadId(null);
          } else {
            setAnalysisError(message);
          }
        }
      }
    }

    void check();

    const timer = window.setInterval(() => {
      if (!finished) void check();
    }, 5000);

    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [activeUploadId, accessToken, storageKey, fetchAnalysis]);

  function selectFile(selected: File | undefined) {
    if (!selected || busy.current) return;

    const issue = validateVideo(selected);
    setError(issue);

    if (issue) return;

    if (previewRef.current) {
      URL.revokeObjectURL(previewRef.current);
    }

    const url = URL.createObjectURL(selected);
    previewRef.current = url;

    setPreview(url);
    setFile(selected);
    setResult(null);
    setProgress(0);
  }

  async function upload() {
    if (!file || busy.current) return;

    const issue = validateVideo(file);

    if (issue) {
      setError(issue);
      return;
    }

    const cleanTitle = title.trim();

    if (
      !cleanTitle ||
      cleanTitle.length > 100 ||
      /[\x00-\x1f\x7f]/.test(cleanTitle)
    ) {
      setError("Please provide a title of 1 to 100 characters.");
      return;
    }

    busy.current = true;

    setError(null);
    setResult(null);
    setProgress(0);
    setActiveUploadId(null);
    setAnalysisResult(null);
    setAnalysisError(null);

    const current = new AbortController();
    controller.current = current;

    try {
      const uploaded = await uploadMp4(
        file,
        cleanTitle,
        setStage,
        setProgress,
        accessToken,
        current.signal
      );

      if (!current.signal.aborted) {
        setResult(uploaded);
        onUploaded?.();
        setActiveUploadId(uploaded.upload_id);

        try {
          window.localStorage.setItem(
            storageKey,
            uploaded.upload_id
          );
        } catch {
          // Optional storage.
        }
      }
    } catch (e) {
      if (!current.signal.aborted) {
        setError(
          e instanceof Error ? e.message : "Upload failed."
        );
      }
    } finally {
      busy.current = false;
      setStage(null);
    }
  }

  useEffect(() => {
    setActiveUploadId(
      userSub ? window.localStorage.getItem(storageKey) : null
    );
    setAnalysisResult(null);
  }, [userSub, storageKey]);

  const stageLabel =
    stage === "signing"
      ? "Preparing secure upload…"
      : "Saving your video…";

  // Prefer the saved title from the backend.
  // Only use the form title if it belongs to the current upload.
  const displayTitle =
    analysisResult?.title ||
    (result?.upload_id === activeUploadId
      ? title.trim()
      : "") ||
    "Untitled";

  // Show the completed heading instead of "Preparing" forever.
  const reflectionHeading =
    analysisResult?.status === "completed"
      ? "Your reflection"
      : "Preparing your reflection";

  return (
    <>
      <div className="page-heading">
        <div className="eyebrow">YOUR PRIVATE NOTEBOOK</div>
        <h1>A moment for you.</h1>
        <p>
          Save a moment and come back to it whenever you like.
          Choose a short video or record one to begin.
        </p>
      </div>

      <div className="upload-layout">
        <section
          className="panel upload-panel"
          aria-labelledby="cloud-upload-heading"
        >
          <div className="panel-heading">
            <span className="step-number">01</span>
            <div>
              <h2 id="cloud-upload-heading">
                Choose your video
              </h2>
              <p>MP4 or WebM, up to 30 MiB.</p>
            </div>
          </div>

          <div
            className={`drop-zone ${dragging ? "dragging" : ""}`}
            onDragOver={(e) => {
              e.preventDefault();
              if (!stage) setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragging(false);

              if (e.dataTransfer.files.length > 1) {
                setError("Choose one video at a time.");
              } else {
                selectFile(e.dataTransfer.files[0]);
              }
            }}
          >
            <span className="upload-icon">
              <Icon name="upload" size={29} />
            </span>

            <h3>
              {file
                ? "A different moment in mind?"
                : "Drop your video here"}
            </h3>

            <p>or choose a file from your device</p>

            <div className="upload-choice-actions">
              <button
                type="button"
                className="button button-secondary"
                disabled={!!stage}
                onClick={() => input.current?.click()}
              >
                {file ? "Change video" : "Choose video"}
              </button>
              <button
                type="button"
                className="button button-secondary"
                disabled={!!stage}
                aria-haspopup="dialog"
                onClick={() => setRecordDialogOpen(true)}
              >
                <Icon name="video" size={17} /> Record a video
              </button>
            </div>

            <input
              ref={input}
              className="visually-hidden"
              type="file"
              accept=".mp4,.webm,video/mp4,video/webm"
              aria-label="Choose video"
              disabled={!!stage}
              onChange={(e) => {
                selectFile(e.target.files?.[0]);
                e.target.value = "";
              }}
            />
          </div>

          {file && (
            <div className="selected-file">
              <span className="file-icon">
                <Icon name="video" />
              </span>

              <div>
                <strong>{file.name}</strong>
                <span>
                  {fileSize(file.size)} · {file.name.startsWith("reverie-recording-") ? "Recorded video" : "Selected video"}
                </span>
              </div>

              <Icon name="check" size={19} />
            </div>
          )}

          <label
            className="journal-title-field"
            htmlFor="journal-title"
          >
            <strong>Journal title</strong>

            <input
              id="journal-title"
              type="text"
              maxLength={100}
              placeholder="e.g. A day worth remembering"
              value={title}
              onChange={(event) =>
                setTitle(event.target.value)
              }
              disabled={!!stage}
            />

            <span className="muted">
              Required · {title.trim().length}/100 characters
            </span>
          </label>

          {error && <ErrorNotice message={error} />}

          {result && (
            <div
              className="cloud-upload-success"
              role="status"
            >
              <strong>Your video has been saved.</strong>
              <p>
                Your reflection will be ready shortly.
                You can revisit this entry in Journal history.
              </p>
            </div>
          )}

          <div className="upload-action">
            <button
              className="button button-primary"
              disabled={
                !file || !title.trim() || !!stage
              }
              onClick={() => void upload()}
            >
              {stage ? (
                <span className="spinner" />
              ) : (
                <Icon name="upload" size={18} />
              )}

              {" "}
              {stage
                ? stageLabel
                : result
                  ? "Upload another copy"
                  : "Save journal"}
            </button>

            {stage && (
              <div
                className="cloud-progress-wrap"
                role="status"
              >
                <progress
                  max={100}
                  value={progress}
                  aria-label="Upload progress"
                />

                <span>
                  {stage === "signing"
                    ? "Preparing your private upload…"
                    : `${progress}% uploaded`}
                </span>
              </div>
            )}

            <p>Only you can view your saved journals.</p>
          </div>
        </section>

        <aside className="upload-aside">
          <section className="panel preview-panel">
            <div className="section-label">
              <Icon name="video" size={17} />
              {" "}YOUR PREVIEW
            </div>

            <VideoPreview
              key={preview}
              src={preview}
            />

            <p className="fine-print">
              Preview your moment before saving it to
              your private notebook.
            </p>
          </section>

          <div className="how-it-works">
            <h3>How your journal works</h3>

            <ol>
              <li>
                <span>1</span>
                <div>
                  <strong>Choose or record a video</strong>
                  <p>Choose an MP4 or WebM under 30 MiB, or record in your browser.</p>
                </div>
              </li>

              <li>
                <span>2</span>
                <div>
                  <strong>Save your recording privately</strong>
                  <p>
                    Your recording is uploaded to your private notebook.
                  </p>
                </div>
              </li>

              <li>
                <span>3</span>
                <div>
                  <strong>Revisit your moment</strong>
                  <p>
                    Your transcript and reflection will be ready in your journal.
                  </p>
                </div>
              </li>
            </ol>
          </div>
        </aside>
      </div>

      {recordDialogOpen && (
        <RecordVideoDialog
          onClose={() => setRecordDialogOpen(false)}
          onUseRecording={(recording) => {
            selectFile(recording);
            setRecordDialogOpen(false);
          }}
        />
      )}

      {activeUploadId && (
        <section
          className="cloud-results"
          aria-live="polite"
        >
          <div className="panel">
            <div className="section-label">
              <Icon name="spark" />
              {" "}YOUR REFLECTION
            </div>

            <h2>{reflectionHeading}</h2>

            <p className="muted">
              Journal: <strong>{displayTitle}</strong>
            </p>

            <p>
              Status:{" "}
              <strong>
                {analysisResult?.status === "completed"
                  ? "Ready"
                  : analysisResult?.status === "failed"
                    ? "Unable to finish"
                    : "Preparing your reflection"}
              </strong>
            </p>

            {analysisError && (
              <ErrorNotice message={analysisError} />
            )}

            {analysisResult?.status === "failed" && (
              <ErrorNotice
                message={
                  analysisResult.error ??
                  "Processing failed."
                }
              />
            )}

            {analysisResult &&
              !["failed", "completed"].includes(
                analysisResult.status
              ) && (
                <p className="muted">
                  This may take a few minutes.
                  Your reflection will appear here when ready.
                </p>
              )}
          </div>

          {active && analysisResult && (
            <>
              {analysisResult.transcript?.trim() && onOpenPage && <button className="button button-primary" onClick={() => onOpenPage(analysisResult.created_at)}>Customize today’s page</button>}
              <TranscriptPanel key={activeUploadId} transcript={analysisResult.transcript} title={displayTitle}
                pending={["awaiting_upload", "queued", "transcribing", "analyzing"].includes(analysisResult.status)} />
              {analysisResult.transcript_error && <ErrorNotice message={analysisResult.transcript_error} />}
            </>
          )}
          {analysisResult?.analysis && (
            <ReflectionPanel
              reflection={analysisResult.analysis}
            />
          )}
        </section>
      )}
    </>
  );
}
