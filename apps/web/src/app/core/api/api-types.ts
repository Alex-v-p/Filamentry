/** Type helpers that read requests and responses from a generated `paths` type. */

export type ApiMethod = 'get' | 'post' | 'put' | 'patch' | 'delete';

/** The URLs that offer `Method`. A missing method is generated as `get?: never`. */
export type PathsWith<Paths, Method extends ApiMethod> = {
  [Url in keyof Paths]: Paths[Url] extends Record<Method, object> ? Url : never;
}[keyof Paths] &
  string;

export type Operation<Paths, Url extends keyof Paths, Method extends ApiMethod> =
  Paths[Url] extends Record<Method, infer Found> ? Found : never;

type Parameters<Op> = Op extends { parameters: infer Found } ? Found : never;

type PathOption<Op> =
  Parameters<Op> extends { path: infer Path }
    ? [Path] extends [never]
      ? { path?: never }
      : { path: Path }
    : { path?: never };

type QueryOf<Op> = 'query' extends keyof Parameters<Op>
  ? Exclude<Parameters<Op>['query'], undefined>
  : never;

type QueryOption<Op> = [QueryOf<Op>] extends [never]
  ? { query?: never }
  : Parameters<Op> extends { query: unknown }
    ? { query: QueryOf<Op> }
    : { query?: QueryOf<Op> };

type RequestBodyOf<Op> = 'requestBody' extends keyof Op
  ? Exclude<Op['requestBody'], undefined>
  : never;

type ContentOf<Body> = Body extends { content: infer Content } ? Content : never;

type BodyValue<Content> = Content extends { 'application/json': infer Json }
  ? Json
  : Content extends { 'multipart/form-data': unknown }
    ? FormData
    : never;

type BodyOption<Op> = [RequestBodyOf<Op>] extends [never]
  ? { body?: never }
  : Op extends { requestBody: unknown }
    ? { body: BodyValue<ContentOf<RequestBodyOf<Op>>> }
    : { body?: BodyValue<ContentOf<RequestBodyOf<Op>>> };

type HeaderOf<Op> = 'header' extends keyof Parameters<Op>
  ? Exclude<Parameters<Op>['header'], undefined>
  : never;

/** Required where the operation requires the `Idempotency-Key` header; see `UserIntent`. */
type IdempotencyOption<Op> = [HeaderOf<Op>] extends [never]
  ? { idempotencyKey?: string }
  : HeaderOf<Op> extends { 'Idempotency-Key': string }
    ? { idempotencyKey: string }
    : { idempotencyKey?: string };

export type RequestOptions<Op> = PathOption<Op> &
  QueryOption<Op> &
  BodyOption<Op> &
  IdempotencyOption<Op>;

/** The options argument may be left out when nothing in it is required. */
export type RequestArguments<Op> =
  Record<never, never> extends RequestOptions<Op>
    ? [options?: RequestOptions<Op>]
    : [options: RequestOptions<Op>];

type Responses<Op> = Op extends { responses: infer Found } ? Found : never;

type JsonOf<Response> = Response extends { content: { 'application/json': infer Json } }
  ? Json
  : void;

export type ResponseBody<Op> = 200 extends keyof Responses<Op>
  ? JsonOf<Responses<Op>[200]>
  : 201 extends keyof Responses<Op>
    ? JsonOf<Responses<Op>[201]>
    : 202 extends keyof Responses<Op>
      ? JsonOf<Responses<Op>[202]>
      : void;
