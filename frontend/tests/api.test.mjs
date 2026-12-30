import { test } from "node:test";
import assert from "node:assert/strict";

// The browser's window: the client signals sign-in and changes on it.
globalThis.window = new EventTarget();
const { api, call, download, readRows, setCsrf, ApiError } =
  await import("../src/api/client.ts");

function respond(status, body) {
  const requests = [];
  globalThis.fetch = async (request) => {
    requests.push(request);
    return new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    });
  };
  return requests;
}

test("a write carries the session's CSRF token and returns the data", async () => {
  setCsrf("synthetic-csrf");
  const requests = respond(200, { id: "n_1", body: "Synthetic.", version: 1 });
  const note = await call(
    api.POST("/api/v1/jobs/{job_id}/notes", {
      params: { path: { job_id: "j_1" } },
      body: { body: "Synthetic." },
    }),
  );
  assert.equal(note.id, "n_1");
  assert.equal(requests[0].headers.get("X-CSRF-Token"), "synthetic-csrf");
  assert.equal(
    requests[0].headers.get("X-Chai-Time-Zone"),
    Intl.DateTimeFormat().resolvedOptions().timeZone,
  );
  assert.equal(new URL(requests[0].url).pathname, "/api/v1/jobs/j_1/notes");
});

test("a request arrives with the words, lists and gaps it was made with", async () => {
  const requests = respond(200, {});
  const odd = "a/b c?d=e&f#g%h+i ä";
  await call(
    api.GET("/api/v1/jobs/{job_id}", { params: { path: { job_id: odd } } }),
  );
  await call(
    api.GET("/api/v1/jobs", {
      params: {
        query: {
          q: odd,
          ids: ["j_1", "j&2"],
          fit: [],
          stage: null,
          company: undefined,
          offset: 0,
          unread: false,
        },
      },
    }),
  );
  await call(api.GET("/api/v1/jobs"));
  const [record, list, plain] = requests.map((request) => new URL(request.url));
  assert.equal(record.pathname, `/api/v1/jobs/${encodeURIComponent(odd)}`);
  assert.equal(record.search, "");
  assert.deepEqual(
    [...list.searchParams],
    [
      ["q", odd],
      ["ids", "j_1"],
      ["ids", "j&2"],
      ["offset", "0"],
      ["unread", "false"],
    ],
  );
  assert.equal(plain.href, "http://localhost/api/v1/jobs");
  assert.equal(requests[0].headers.get("Content-Type"), null);
  assert.equal(requests[0].headers.get("Accept"), "application/json");
});

test("a record is sent as JSON, a file as the bytes it has", async () => {
  const requests = respond(200, {});
  await keepNote();
  const bytes = new Uint8Array([0, 255, 13, 10]);
  await call(
    api.POST("/api/v1/career/import/file", {
      body: new File([bytes], "cv.pdf", { type: "application/pdf" }),
    }),
  );
  const [note, file] = requests;
  assert.equal(note.headers.get("Content-Type"), "application/json");
  assert.deepEqual(await note.json(), { body: "Synthetic." });
  assert.equal(file.headers.get("Content-Type"), "application/octet-stream");
  assert.deepEqual(new Uint8Array(await file.arrayBuffer()), bytes);
});

test("a failure that is not the backend's own keeps its status", async () => {
  for (const body of ["<h1>Bad gateway</h1>", "", '"text"', "null"]) {
    globalThis.fetch = async () => new Response(body, { status: 502 });
    await assert.rejects(call(api.GET("/api/v1/jobs")), {
      name: "Error",
      code: "request_failed",
      status: 502,
    });
  }
  const offline = new TypeError("Failed to fetch");
  globalThis.fetch = async () => {
    throw offline;
  };
  await assert.rejects(call(api.GET("/api/v1/jobs")), offline);
});

/** An answer whose text breaks off with `error` after its first letters. */
const brokenOff = (status, error) =>
  new Response(
    new ReadableStream({
      start(stream) {
        stream.enqueue(new TextEncoder().encode('{"error":'));
        stream.error(error);
      },
    }),
    { status },
  );

test("an answer that breaks off is a lost connection, whatever its status", async () => {
  setCsrf("old", "w_1");
  for (const error of [
    new TypeError("network error"),
    new DOMException("Aborted", "AbortError"),
    new DOMException("Timed out", "TimeoutError"),
  ])
    for (const status of [200, 403, 502]) {
      globalThis.fetch = async () => brokenOff(status, error);
      await assert.rejects(call(api.GET("/api/v1/jobs")), error);
      await assert.rejects(keepNote(), error);
    }
  // For bytes the status alone says whether chai refused.
  globalThis.location = { origin: "http://chai.example.test" };
  globalThis.fetch = async () => brokenOff(409, new TypeError("network error"));
  await assert.rejects(download("/api/v1/files/f_1/content"), { status: 409 });
});

test("an answer without a text is nothing, and one that is no JSON fails", async () => {
  for (const status of [200, 204]) {
    globalThis.fetch = async () => new Response(null, { status });
    assert.equal(await call(api.GET("/api/v1/jobs")), undefined);
  }
  globalThis.fetch = async () => new Response("<h1>chai</h1>");
  await assert.rejects(call(api.GET("/api/v1/jobs")), SyntaxError);
});

test("a cancelled request ends as cancelled, before and after it was sent", async () => {
  const leaving = new AbortController();
  globalThis.fetch = (request) =>
    new Promise((_, reject) => {
      const stop = () => reject(request.signal.reason);
      if (request.signal.aborted) stop();
      else request.signal.addEventListener("abort", stop);
    });
  const { signal } = leaving;
  const sent = call(api.GET("/api/v1/jobs", { signal }));
  leaving.abort();
  await assert.rejects(sent, { name: "AbortError" });
  await assert.rejects(call(api.GET("/api/v1/jobs", { signal })), {
    name: "AbortError",
  });
});

test("every request names the zone the person is in, a repeated one too", async () => {
  setCsrf("old", "w_1");
  const zones = [];
  globalThis.fetch = async (input, init) => {
    const request = new Request(input, init);
    if (request.url.endsWith("/session"))
      return Response.json({
        authenticated: true,
        workspace: "w_1",
        csrf_token: "new",
      });
    zones.push(request.headers.get("X-Chai-Time-Zone"));
    return request.method === "GET" || zones.length > 2
      ? Response.json({})
      : Response.json({ error: { code: "csrf" } }, { status: 403 });
  };
  await call(api.GET("/api/v1/jobs"));
  await keepNote();
  const { timeZone } = Intl.DateTimeFormat().resolvedOptions();
  assert.deepEqual(zones, [timeZone, timeZone, timeZone]);
});

test("a failed request throws the backend's error and a 401 asks to sign in", async () => {
  respond(409, {
    error: {
      code: "conflict",
      status: 409,
      message: "This record changed.",
      details: { current_version: 3, id: "j_1" },
    },
  });
  await assert.rejects(
    call(
      api.GET("/api/v1/jobs/{job_id}", { params: { path: { job_id: "j_1" } } }),
    ),
    (error) =>
      error instanceof ApiError &&
      error.code === "conflict" &&
      error.currentVersion === 3,
  );
  let unauthorized = 0;
  window.addEventListener("chai:unauthorized", () => unauthorized++);
  respond(401, {
    error: { code: "unauthorized", status: 401, message: "Sign in." },
  });
  await assert.rejects(call(api.GET("/api/v1/jobs")), { status: 401 });
  respond(401, {
    error: { code: "unauthorized", status: 401, message: "Sign in." },
  });
  await assert.rejects(call(api.GET("/api/v1/auth/session")));
  assert.equal(unauthorized, 1);
});

/** A server whose session has the token "new": what it was asked, in order. */
function signedInAgain(session) {
  const asked = [];
  globalThis.fetch = async (input, init) => {
    const request = new Request(input, init);
    const { pathname } = new URL(request.url);
    const token = request.headers.get("X-CSRF-Token");
    asked.push(`${pathname.split("/").at(-1)} ${token}`);
    if (pathname.endsWith("/session")) return Response.json(session);
    if (token !== "new")
      return Response.json(
        { error: { code: "csrf", status: 403, message: "Reload." } },
        { status: 403 },
      );
    return Response.json(await request.json());
  };
  return asked;
}
const keepNote = () =>
  call(
    api.POST("/api/v1/jobs/{job_id}/notes", {
      params: { path: { job_id: "j_1" } },
      body: { body: "Synthetic." },
    }),
  );

test("a write refused after a new sign-in elsewhere is sent once more", async () => {
  setCsrf("old", "w_1");
  const session = { authenticated: true, workspace: "w_1", csrf_token: "new" };
  const asked = signedInAgain(session);
  assert.deepEqual(await keepNote(), { body: "Synthetic." });
  assert.deepEqual(asked, ["notes old", "session null", "notes new"]);
  // The next write has the new token at once.
  await keepNote();
  assert.deepEqual(asked.slice(3), ["notes new"]);
  // A token that is refused again is not asked for without end.
  setCsrf("old", "w_1");
  const refused = signedInAgain({ ...session, csrf_token: "newer" });
  await assert.rejects(keepNote(), { code: "csrf" });
  assert.deepEqual(refused, ["notes old", "session null", "notes newer"]);
});

test("a refused write is not repeated for nobody or for another workspace", async () => {
  for (const session of [
    { authenticated: false },
    { authenticated: true, workspace: "w_2", csrf_token: "new" },
  ]) {
    setCsrf("old", "w_1");
    const asked = signedInAgain(session);
    await assert.rejects(keepNote(), { code: "csrf" });
    assert.deepEqual(asked, ["notes old", "session null"]);
  }
});

test("why a field was refused is said in the server's own sentence", async () => {
  const message = "The file name holds characters that nobody can see.";
  respond(422, {
    error: {
      code: "validation",
      status: 422,
      details: [
        { field: ["body", "name"], message: `Value error, ${message}` },
      ],
    },
  });
  await assert.rejects(call(api.GET("/api/v1/jobs")), (error) => {
    assert.deepEqual(error.fields, [`name: ${message}`]);
    return true;
  });
});

test("a server failure without a message does not say what was saved", async () => {
  respond(503, {});
  await assert.rejects(call(api.GET("/api/v1/jobs")), {
    status: 503,
    message:
      "Something went wrong on the server. If you were saving, check what is stored before you try again.",
  });
});

test("a long list is read 200 rows at a time, each row once", async () => {
  const all = Array.from({ length: 450 }, (_, index) => ({ id: `j_${index}` }));
  const asked = [];
  const page = await readRows(500, async (limit, offset) => {
    asked.push([limit, offset]);
    // A row that moved up between reads shows again on the next page.
    const start = offset ? offset - 1 : 0;
    return { items: all.slice(start, offset + limit), total: all.length };
  });
  assert.deepEqual(asked, [
    [200, 0],
    [200, 200],
    [100, 400],
  ]);
  assert.equal(page.total, 450);
  assert.deepEqual(
    page.items.map((item) => item.id),
    all.map((item) => item.id),
  );
});

test("a list that ends on its first page is asked for once", async () => {
  let asked = 0;
  const page = { items: [{ id: "j_1" }], total: 1 };
  const read = async () => {
    asked += 1;
    return page;
  };
  assert.deepEqual(await readRows(Infinity, read), page);
  assert.equal(asked, 1);
});

test("a download has the full name of its file, and the plain one if there is no other", async () => {
  globalThis.location = { origin: "http://chai.example.test" };
  for (const [names, name] of [
    [
      `filename="Ada____CV.pdf"; filename*=UTF-8''Ada_%E4%BE%8B_CV.pdf`,
      "Ada_例_CV.pdf",
    ],
    ['filename="chai-export.json"', "chai-export.json"],
  ]) {
    globalThis.fetch = async () =>
      new Response("x", {
        headers: { "Content-Disposition": `attachment; ${names}` },
      });
    assert.equal((await download("/api/v1/files/f_1/content")).filename, name);
  }
});

test("an update may reload only into the same signed-in workspace", async () => {
  const { sameWorkspace } = await import("../src/api/client.ts");
  setCsrf("synthetic-csrf", "first");
  for (const [authenticated, workspace, expected] of [
    [true, "other", false],
    [false, "first", false],
    [true, "first", true],
  ]) {
    respond(200, { authenticated, workspace });
    assert.equal(await sameWorkspace(), expected);
  }
  setCsrf("");
});
