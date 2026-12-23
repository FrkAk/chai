// How my papers look: the templates of CVs and letters, with their files
// (fonts, images, class files, a sample PDF), read and written through the
// generated client. Bytes go through upload grants (files_reserve_upload).
import { useQuery } from "@tanstack/react-query";
import { api, call, download, readRows, type Schema } from "../api/client";
import { upload } from "../api/upload";
import { useApiMutation } from "./mutation";

export type Template = Schema<"Template">;
export type TemplateKind = "cv" | "letter";
export type TemplateFile = Schema<"WorkspaceFile">;

export const templateKeys = {
  list: ["templates", "list"] as const,
  one: (id: string) => ["templates", "one", id] as const,
  files: (id: string) => ["files", "list", { template: id }] as const,
};

export function useTemplates() {
  return useQuery({
    queryKey: templateKeys.list,
    queryFn: ({ signal }) =>
      readRows(Number.POSITIVE_INFINITY, (limit, offset) =>
        call(
          api.GET("/api/v1/templates", {
            params: { query: { summary: true, limit, offset } },
            signal,
          }),
        ),
      ),
  });
}

export function useTemplate(id: string | null) {
  return useQuery({
    queryKey: templateKeys.one(id ?? ""),
    enabled: !!id,
    queryFn: ({ signal }) =>
      call(
        api.GET("/api/v1/templates/{template_id}", {
          params: { path: { template_id: id! } },
          signal,
        }),
      ),
  });
}

/** Every file of a template, read 200 at a time. */
const templateFiles = (id: string, signal?: AbortSignal) =>
  readRows(Number.POSITIVE_INFINITY, (limit, offset) =>
    call(
      api.GET("/api/v1/files", {
        params: {
          query: { owner_type: "template", owner_id: id, limit, offset },
        },
        signal,
      }),
    ),
  );

export function useTemplateFiles(id: string | null) {
  return useQuery({
    queryKey: templateKeys.files(id ?? ""),
    enabled: !!id,
    queryFn: ({ signal }) => templateFiles(id!, signal),
  });
}

export type NewTemplate = Schema<"TemplateCreate">;

export function useCreateTemplate() {
  return useApiMutation({
    touches: ["templates"],
    mutationFn: (body: NewTemplate) =>
      call(api.POST("/api/v1/templates", { body })),
  });
}

type TemplateChange = Omit<Schema<"TemplateUpdate">, "expected_version">;

/** Edit a template with its version; a conflict keeps the form's draft. */
export function useUpdateTemplate(template: Template | undefined) {
  return useApiMutation({
    touches: ["templates"],
    mutationFn: (change: TemplateChange) =>
      call(
        api.PATCH("/api/v1/templates/{template_id}", {
          params: { path: { template_id: template!.id } },
          body: { ...change, expected_version: template!.version },
        }),
      ),
  });
}

export function useDeleteTemplate() {
  return useApiMutation({
    touches: ["templates", "files"],
    drops: (template) => [
      templateKeys.one(template.id),
      templateKeys.files(template.id),
    ],
    mutationFn: (template: Template) =>
      call(
        api.DELETE("/api/v1/templates/{template_id}", {
          params: {
            path: { template_id: template.id },
            query: { expected_version: template.version },
          },
        }),
      ),
  });
}

export function useUploadFiles(templateId: string) {
  return useApiMutation({
    touches: ["files", "templates"],
    mutationFn: async (files: File[]) => {
      for (const file of files) await upload("template", templateId, file);
      return files.length;
    },
  });
}

export function useDeleteFile() {
  return useApiMutation({
    touches: ["files", "templates"],
    mutationFn: (file: TemplateFile) =>
      call(
        api.DELETE("/api/v1/files/{file_id}", {
          params: {
            path: { file_id: file.id },
            query: { expected_version: file.version },
          },
        }),
      ),
  });
}

/** A file's bytes, with the session. */
const fileBytes = (file: TemplateFile) =>
  download(`/api/v1/files/${encodeURIComponent(file.id)}/content?inline=false`);

/**
 * A copy of a template under a new name, with copies of its files. The
 * copy is never the default. With the same `key` it goes on where it stopped.
 */
export function useDuplicateTemplate() {
  return useApiMutation({
    touches: ["templates", "files"],
    mutationFn: async ({
      template,
      name,
      key,
    }: {
      template: Template;
      name: string;
      key: string;
    }) => {
      const full = await call(
        api.GET("/api/v1/templates/{template_id}", {
          params: { path: { template_id: template.id } },
        }),
      );
      const copy = await call(
        api.POST("/api/v1/templates", {
          body: {
            name,
            kind: full.kind as TemplateKind,
            tex: full.tex ?? "",
            guidance: full.guidance ?? "",
            rules: full.rules ?? {},
            is_default: false,
            idempotency_key: key,
          },
        }),
      );
      const files = await templateFiles(template.id);
      const there = (await templateFiles(copy.id)).items.map(
        ({ name }) => name,
      );
      for (const file of files.items) {
        if (there.includes(file.name)) continue;
        const { blob } = await fileBytes(file);
        await upload(
          "template",
          copy.id,
          new File([blob], file.name, { type: file.media_type }),
        );
      }
      return copy;
    },
  });
}
