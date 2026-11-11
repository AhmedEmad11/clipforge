/** Options for a raw-body upload: the file is sent as is, with the name in the query string. */
export const rawBody = {
  bodySerializer: (b: unknown) => b as BodyInit,
  headers: { "Content-Type": "application/octet-stream" },
};
