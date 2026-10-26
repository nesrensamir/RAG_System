const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL!;
const CLIENT_ID = process.env.NEXT_PUBLIC_CLIENT_ID || "demo-client";

export type AskResponse = {
  answer: string;
};

export type DocumentItem = {
  id: number;
  client_id: string;
  title: string;
  file: string;
  status: string;
  chunk_count: number;
  error_message: string | null;
  created_at: string;
};

function getErrorMessage(data: unknown, fallback: string) {
  if (typeof data === "object" && data !== null) {
    const obj = data as Record<string, unknown>;
    if (typeof obj.error === "string") return obj.error;
    if (typeof obj.message === "string") return obj.message;
  }
  return fallback;
}

export async function askQuestion(question: string): Promise<AskResponse> {
  const res = await fetch(`${API_BASE_URL}/ask/`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      client_id: CLIENT_ID,
      question,
    }),
  });

  const data = await res.json();

  if (!res.ok) {
    throw new Error(getErrorMessage(data, "Failed to ask question"));
  }

  return data;
}

export async function askQuestionStream(
  question: string,
  onChunk: (chunk: string) => void
) {
  const response = await fetch(`${API_BASE_URL}/ask-stream/`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      client_id: CLIENT_ID,
      question,
    }),
  });

  if (!response.ok || !response.body) {
    let message = "Streaming request failed";
    try {
      const data = await response.json();
      message = getErrorMessage(data, message);
    } catch {
      // ignore
    }
    throw new Error(message);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });

    const events = buffer.split("\n\n");
    buffer = events.pop() || "";

    for (const event of events) {
      if (!event.startsWith("data: ")) continue;

      const data = event.slice(6);

      if (data === "[DONE]") {
        return;
      }

      if (data.startsWith("[ERROR]")) {
        throw new Error(data.replace("[ERROR]", "").trim());
      }

      onChunk(data);
    }
  }
}

export async function getDocuments(): Promise<DocumentItem[]> {
  const res = await fetch(`${API_BASE_URL}/documents/?client_id=${CLIENT_ID}`, {
    cache: "no-store",
  });

  const data = await res.json();

  if (!res.ok) {
    throw new Error(getErrorMessage(data, "Failed to load documents"));
  }

  return data;
}

export async function uploadDocument(formData: FormData) {
  const res = await fetch(`${API_BASE_URL}/upload-pdf/`, {
    method: "POST",
    body: formData,
  });

  const data = await res.json();

  if (!res.ok) {
    throw new Error(getErrorMessage(data, "Upload failed"));
  }

  return data;
}

export async function indexDocument(documentId: number) {
  const res = await fetch(`${API_BASE_URL}/documents/${documentId}/index/`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      client_id: CLIENT_ID,
    }),
  });

  const data = await res.json();

  if (!res.ok) {
    throw new Error(getErrorMessage(data, "Index failed"));
  }

  return data;
}

export async function deleteDocument(documentId: number) {
  const res = await fetch(
    `${API_BASE_URL}/documents/${documentId}/delete/?client_id=${CLIENT_ID}`,
    {
      method: "DELETE",
    }
  );

  const data = await res.json();

  if (!res.ok) {
    throw new Error(getErrorMessage(data, "Delete failed"));
  }

  return data;
}

export function getClientId() {
  return CLIENT_ID;
}
