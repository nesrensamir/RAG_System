"use client";

import { useEffect, useState } from "react";
import {
  deleteDocument,
  getClientId,
  getDocuments,
  indexDocument,
  uploadDocument,
  type DocumentItem,
} from "@/lib/api";

export default function DocumentsPage() {
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [title, setTitle] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState("");

  const clientId = getClientId();

  const loadDocuments = async () => {
    try {
      const data = await getDocuments();
      setDocuments(data);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Failed to load documents");
    }
  };

  useEffect(() => {
    loadDocuments();
  }, []);

  const handleUpload = async () => {
    if (!title.trim() || !file) {
      setMessage("Please select a PDF and enter a title.");
      return;
    }

    const formData = new FormData();
    formData.append("client_id", clientId);
    formData.append("title", title);
    formData.append("file", file);

    setLoading(true);
    setMessage("");

    try {
      await uploadDocument(formData);
      setTitle("");
      setFile(null);
      await loadDocuments();
      setMessage("PDF uploaded successfully.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Upload failed");
    } finally {
      setLoading(false);
    }
  };

  const handleIndex = async (id: number) => {
    setLoading(true);
    setMessage("");

    try {
      await indexDocument(id);
      await loadDocuments();
      setMessage("Document indexed successfully.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Index failed");
    } finally {
      setLoading(false);
    }
  };

  const handleDelete = async (id: number) => {
    const confirmed = window.confirm("Delete this document and its vector data?");
    if (!confirmed) return;

    setLoading(true);
    setMessage("");

    try {
      await deleteDocument(id);
      await loadDocuments();
      setMessage("Document deleted successfully.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Delete failed");
    } finally {
      setLoading(false);
    }
  };

  const statusColor = (status: string) => {
    switch (status) {
      case "ready":
        return "bg-emerald-100 text-emerald-700";
      case "processing":
        return "bg-amber-100 text-amber-700";
      case "failed":
        return "bg-red-100 text-red-700";
      default:
        return "bg-slate-100 text-slate-700";
    }
  };

  return (
    <main className="mx-auto max-w-6xl p-6">
      <div className="mb-6 rounded-3xl border border-slate-200 bg-white p-6 shadow-sm">
        <h2 className="text-xl font-semibold">Documents</h2>
        <p className="mt-1 text-sm text-slate-500">
          Current client: <span className="font-medium">{clientId}</span>
        </p>
      </div>

      <div className="grid gap-6 lg:grid-cols-[380px_1fr]">
        <section className="rounded-3xl border border-slate-200 bg-white p-6 shadow-sm">
          <h3 className="mb-2 text-lg font-semibold">Upload PDF</h3>
          <p className="mb-5 text-sm text-slate-500">
            Upload first, then click index to prepare it for chat.
          </p>

          <div className="space-y-4">
            <input
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Document title"
              className="w-full rounded-2xl border border-slate-300 px-4 py-3 outline-none placeholder:text-slate-400 focus:border-blue-500 focus:ring-2 focus:ring-blue-200"
            />

            <input
              type="file"
              accept=".pdf"
              onChange={(e) => setFile(e.target.files?.[0] || null)}
              className="w-full rounded-2xl border border-slate-300 px-4 py-3"
            />

            <button
              onClick={handleUpload}
              disabled={loading}
              className="w-full rounded-2xl bg-blue-600 px-4 py-3 font-medium text-white hover:bg-blue-700 disabled:opacity-60"
            >
              Upload PDF
            </button>

            {message && (
              <div className="rounded-2xl bg-slate-100 px-4 py-3 text-sm text-slate-700">
                {message}
              </div>
            )}
          </div>
        </section>

        <section className="rounded-3xl border border-slate-200 bg-white p-6 shadow-sm">
          <h3 className="mb-2 text-lg font-semibold">Uploaded Documents</h3>
          <p className="mb-5 text-sm text-slate-500">
            Manage your files and index them before asking questions.
          </p>

          <div className="space-y-4">
            {documents.length === 0 ? (
              <div className="rounded-2xl border border-dashed border-slate-300 p-6 text-sm text-slate-500">
                No documents yet.
              </div>
            ) : (
              documents.map((doc) => (
                <div
                  key={doc.id}
                  className="flex flex-col gap-4 rounded-2xl border border-slate-200 p-4 md:flex-row md:items-center md:justify-between"
                >
                  <div className="min-w-0">
                    <div className="truncate text-base font-semibold text-slate-900">
                      {doc.title}
                    </div>

                    <div className="mt-2 flex flex-wrap items-center gap-2">
                      <span
                        className={`rounded-full px-3 py-1 text-xs font-medium ${statusColor(
                          doc.status
                        )}`}
                      >
                        {doc.status}
                      </span>

                      <span className="text-sm text-slate-500">
                        Chunks: <span className="font-medium">{doc.chunk_count}</span>
                      </span>
                    </div>

                    {doc.error_message && (
                      <div className="mt-2 text-sm text-red-600">
                        Error: {doc.error_message}
                      </div>
                    )}
                  </div>

                  <div className="flex shrink-0 gap-2">
                    <button
                      onClick={() => handleIndex(doc.id)}
                      disabled={loading}
                      className="rounded-xl bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-700 disabled:opacity-60"
                    >
                      Index
                    </button>

                    <button
                      onClick={() => handleDelete(doc.id)}
                      disabled={loading}
                      className="rounded-xl bg-red-600 px-4 py-2 text-sm font-medium text-white hover:bg-red-700 disabled:opacity-60"
                    >
                      Delete
                    </button>
                  </div>
                </div>
              ))
            )}
          </div>
        </section>
      </div>
    </main>
  );
}
