/**
 * 极简 HTTP 客户端：拦截器原来靠 axios，实际上只用到「拆统一包体 + 错误翻译」。
 * 换成原生 fetch 后省掉一个 40KB 级依赖，并且能把 AbortSignal 一路传下去，
 * 搜索框连续输入时可以直接取消上一笔请求。
 */

/** 后端统一响应包体 */
interface Envelope<T> {
  code: number
  message: string
  data: T
  trace_id: string | null
}

export interface RequestOptions {
  /** 外部取消信号（组件卸载、搜索词变化） */
  signal?: AbortSignal
}

const BASE = '/api'
const DEFAULT_TIMEOUT = 10_000
/** 纪要抽取、项目分析会同步等模型几十秒，不能用普通接口的 10 秒超时 */
const MODEL_TIMEOUT = 600_000
const UPLOAD_TIMEOUT = 180_000

function abortError(): DOMException {
  return new DOMException('请求已取消', 'AbortError')
}

export function isAbortError(error: unknown): boolean {
  return (error as { name?: string } | null)?.name === 'AbortError'
}

function httpMessage(status: number): string {
  if (status === 404) return '没找到这条记录，刷新一下看看。'
  if (status === 409) return '内容刚被别处改过，刷新一下再试。'
  if (status === 413) return '文件太大了，先切出要整理的那一段。'
  if (status === 422) return '提交的内容格式不对，检查一下再试。'
  if (status >= 500) return '服务这会儿出了点问题，过一会儿再试。'
  return `请求没成功（${status}）。`
}

async function request<T>(
  method: string,
  url: string,
  body?: unknown,
  options: RequestOptions = {},
  timeout = DEFAULT_TIMEOUT,
): Promise<T> {
  const controller = new AbortController()
  let timedOut = false
  const timer = window.setTimeout(() => {
    timedOut = true
    controller.abort()
  }, timeout)
  const forwardAbort = (): void => controller.abort()
  options.signal?.addEventListener('abort', forwardAbort, { once: true })

  // FormData 必须交给浏览器自己带 boundary，不能手写 Content-Type
  const isForm = typeof FormData !== 'undefined' && body instanceof FormData
  const headers: Record<string, string> = { Accept: 'application/json' }
  let payload: BodyInit | undefined
  if (body !== undefined) {
    if (isForm) {
      payload = body as FormData
    } else {
      headers['Content-Type'] = 'application/json'
      payload = JSON.stringify(body)
    }
  }

  try {
    const response = await fetch(`${BASE}${url}`, {
      method,
      headers,
      body: payload,
      signal: controller.signal,
    })

    const text = await response.text()
    let parsed: Envelope<T> | null = null
    if (text) {
      try {
        parsed = JSON.parse(text) as Envelope<T>
      } catch {
        parsed = null
      }
    }

    if (!response.ok) {
      throw new Error(parsed?.message || httpMessage(response.status))
    }

    if (parsed && typeof parsed.code === 'number') {
      if (parsed.code !== 0) {
        const trace = parsed.trace_id ? `（trace_id: ${parsed.trace_id}）` : ''
        throw new Error(`${parsed.message || `接口返回错误码 ${parsed.code}`}${trace}`)
      }
      return parsed.data
    }

    // 兼容非统一包体的接口（理论上后端都用 ok() 包了一层）
    return parsed as unknown as T
  } catch (error) {
    // 组件主动取消：原样抛出，调用方用 isAbortError 静默忽略
    if (options.signal?.aborted) throw abortError()
    if (timedOut) {
      throw new Error(
        '等得有点久了。模型可能还在后台干活，先刷新看看，别连着点，容易重复生成。',
      )
    }
    if (error instanceof Error && !(error instanceof TypeError)) throw error
    throw new Error('暂时连不上服务，刷新一下再试。')
  } finally {
    window.clearTimeout(timer)
    options.signal?.removeEventListener('abort', forwardAbort)
  }
}

function queryString(params?: Record<string, unknown>): string {
  if (!params) return ''
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== '') {
      search.set(key, String(value))
    }
  }
  const text = search.toString()
  return text ? `?${text}` : ''
}

export function get<T>(url: string, options?: RequestOptions): Promise<T> {
  return request<T>('GET', url, undefined, options)
}

export function patch<T>(url: string, body?: unknown, options?: RequestOptions): Promise<T> {
  return request<T>('PATCH', url, body, options)
}

export function post<T>(url: string, body?: unknown, options?: RequestOptions): Promise<T> {
  return request<T>('POST', url, body, options)
}

/** 模型类长任务：纪要抽取、项目分析，可能需要几十秒到几分钟 */
export function postLong<T>(url: string, body?: unknown, options?: RequestOptions): Promise<T> {
  return request<T>('POST', url, body, options, MODEL_TIMEOUT)
}

export function del<T>(
  url: string,
  params?: Record<string, unknown>,
  options?: RequestOptions,
): Promise<T> {
  return request<T>('DELETE', `${url}${queryString(params)}`, undefined, options)
}

/** 上传录音：FormData 交给浏览器自己带 boundary，不要把 Content-Type 写死 */
export function upload<T>(url: string, form: FormData, options?: RequestOptions): Promise<T> {
  return request<T>('POST', url, form, options, UPLOAD_TIMEOUT)
}
