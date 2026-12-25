import {
  call,
  createApiClient,
  multipartBody,
  resolveBaseUrl,
  type ApiClient,
} from '@/lib/api/client';
import type { components } from '@/lib/api/schema';

export type AdminDocument = components['schemas']['AdminDocumentOut'];
export type AdminDocumentPage = components['schemas']['AdminDocumentList'];
export type DocumentStatus = AdminDocument['status'];
export type ImportPreview = components['schemas']['ImportPreviewResponse'];
export type ImportEntryPreview = components['schemas']['ImportEntryPreview'];
export type ImportConfirmation = components['schemas']['ImportConfirmResponse'];
export type ImportEntryResult = components['schemas']['ImportEntryResult'];
export type PreviousRevision = components['schemas']['PreviousRevisionOut'];
export type DeletedDocument = components['schemas']['DeletedDocumentOut'];
export type DeletedDocumentList = components['schemas']['DeletedDocumentList'];

export const ADMIN_PAGE_SIZE = 20;

export interface ListAdminDocumentsParams {
  q: string;
  status: DocumentStatus | '';
  cursor: string | null;
  limit?: number;
}

/** `GET /v1/admin/documents` (ADM-02): every non-deleted document with its latest revision. */
export function listAdminDocuments(
  params: ListAdminDocumentsParams,
  client: ApiClient = createApiClient(),
): Promise<AdminDocumentPage> {
  return call<AdminDocumentPage>(() =>
    client.GET('/v1/admin/documents', {
      params: {
        query: {
          q: params.q || null,
          status: params.status || null,
          cursor: params.cursor,
          limit: params.limit ?? ADMIN_PAGE_SIZE,
        },
      },
    }),
  );
}

/** `PATCH .../access` (ADM-07): replaces the allowed departments. No job, no reprocessing. */
export function updateAccess(
  documentId: string,
  allowedDepartmentIds: string[],
  client: ApiClient = createApiClient(),
): Promise<AdminDocument> {
  return call<AdminDocument>(() =>
    client.PATCH('/v1/admin/documents/{document_id}/access', {
      params: { path: { document_id: documentId } },
      body: { allowed_department_ids: allowedDepartmentIds },
    }),
  );
}

/** `DELETE /v1/admin/documents/{id}` (ADM-08): a soft delete. */
export function deleteAdminDocument(
  documentId: string,
  client: ApiClient = createApiClient(),
): Promise<void> {
  return call<void>(
    () =>
      client.DELETE('/v1/admin/documents/{document_id}', {
        params: { path: { document_id: documentId } },
      }),
    { empty: true },
  );
}

/** The server's maximum page for "Recently deleted"; further pages follow `next_cursor` (M6-AC21). */
export const DELETED_PAGE_SIZE = 100;

/**
 * `GET /v1/admin/documents/deleted` (M5-03): soft-deleted documents still inside the grace period,
 * one cursor page (M6-AC21). `cursor` is the previous page's `next_cursor`, or null for the first.
 */
export function listDeletedDocuments(
  cursor: string | null = null,
  client: ApiClient = createApiClient(),
): Promise<DeletedDocumentList> {
  return call<DeletedDocumentList>(() =>
    client.GET('/v1/admin/documents/deleted', {
      params: { query: { limit: DELETED_PAGE_SIZE, cursor } },
    }),
  );
}

/** `POST .../restore` (M5-03): undo a delete within the grace period; same id, access and revision. */
export function restoreAdminDocument(
  documentId: string,
  client: ApiClient = createApiClient(),
): Promise<AdminDocument> {
  return call<AdminDocument>(() =>
    client.POST('/v1/admin/documents/{document_id}/restore', {
      params: { path: { document_id: documentId } },
    }),
  );
}

/**
 * `POST .../rollback` (M5-02): make the named previous revision current again. The body names the
 * revision the Admin saw, so a stale or repeated request is refused with `ROLLBACK_NOT_AVAILABLE`.
 */
export function rollbackAdminDocument(
  documentId: string,
  revisionId: string,
  client: ApiClient = createApiClient(),
): Promise<AdminDocument> {
  return call<AdminDocument>(() =>
    client.POST('/v1/admin/documents/{document_id}/rollback', {
      params: { path: { document_id: documentId } },
      body: { revision_id: revisionId },
    }),
  );
}

/** `POST .../retry` (ADM-16). No body and no idempotency key; the server re-checks the precondition. */
export function retryAdminDocument(
  documentId: string,
  client: ApiClient = createApiClient(),
): Promise<AdminDocument> {
  return call<AdminDocument>(() =>
    client.POST('/v1/admin/documents/{document_id}/retry', {
      params: { path: { document_id: documentId } },
    }),
  );
}

export interface UploadDocumentInput {
  file: File;
  title: string;
  ownerDepartmentId: string;
  allowedDepartmentIds: string[];
}

/** `POST /v1/admin/documents` (ADM-03): multipart with one `Idempotency-Key` per user action. */
export function uploadDocument(
  input: UploadDocumentInput,
  idempotencyKey: string,
  client: ApiClient = createApiClient(),
): Promise<AdminDocument> {
  const fields: [string, string | Blob][] = [
    ['file', input.file],
    ['title', input.title],
    ['owner_department_id', input.ownerDepartmentId],
    ...input.allowedDepartmentIds.map((id): [string, string] => ['allowed_department_ids', id]),
  ];
  return call<AdminDocument>(() =>
    client.POST('/v1/admin/documents', {
      params: { header: { 'Idempotency-Key': idempotencyKey } },
      body: multipartBody(fields),
    }),
  );
}

/**
 * `POST .../replace`: a new file for a failed document (ADM-18) or a new version of a ready one (ADM-15,
 * M5). Same idempotency rules as upload.
 */
export function replaceDocumentFile(
  documentId: string,
  file: File,
  idempotencyKey: string,
  client: ApiClient = createApiClient(),
): Promise<AdminDocument> {
  return call<AdminDocument>(() =>
    client.POST('/v1/admin/documents/{document_id}/replace', {
      params: { path: { document_id: documentId }, header: { 'Idempotency-Key': idempotencyKey } },
      body: multipartBody([['file', file]]),
    }),
  );
}

/** `POST /v1/admin/imports/preview` (ADM-12): validates the ZIP and creates nothing. */
export function previewImport(
  file: File,
  client: ApiClient = createApiClient(),
): Promise<ImportPreview> {
  return call<ImportPreview>(() =>
    client.POST('/v1/admin/imports/preview', { body: multipartBody([['file', file]]) }),
  );
}

/** `POST /v1/admin/imports/confirm` (ADM-13): the same ZIP again, with the key of this confirmation. */
export function confirmImport(
  file: File,
  idempotencyKey: string,
  client: ApiClient = createApiClient(),
): Promise<ImportConfirmation> {
  return call<ImportConfirmation>(() =>
    client.POST('/v1/admin/imports/confirm', {
      params: { header: { 'Idempotency-Key': idempotencyKey } },
      body: multipartBody([['file', file]]),
    }),
  );
}

/** URL of the status stream of one document (ING-07). Same origin as the API client, so cookies apply. */
export function documentEventsUrl(documentId: string): string {
  return `${resolveBaseUrl()}/v1/admin/documents/${encodeURIComponent(documentId)}/events`;
}
