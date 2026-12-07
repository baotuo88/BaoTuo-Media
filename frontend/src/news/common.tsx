import {useEffect, useState} from 'react';

export const root = '/admin/news';
export type Page<T> = {items: T[]; total: number; page: number; page_size: number};
export type Source = {
  id: string; name: string; kind: string; platform_key: string | null;
  feed_url: string | null; hotlist_api_url: string | null; enabled: boolean;
  verification_status: string; verification_type: string | null;
  verified_at: string | null; verification_note: string | null;
  terms_url: string | null; terms_reviewed_at: string | null;
  category: string; keywords: string[]; poll_interval_seconds: number;
  last_attempt_at: string | null; last_success_at: string | null; next_crawl_at: string | null;
  safe_error_code: string | null;
};
export type Item = {
  id: string; source_id: string; source_name_snapshot: string; title: string;
  published_at: string | null; author: string | null; summary: string | null;
  canonical_url: string | null; category: string; favorite: boolean;
  first_seen_at: string; last_seen_at: string;
};
export type Snapshot = {
  id: string; source_id: string; list_key: string; rank: number;
  title_snapshot: string; url_snapshot: string | null; heat_value: string | null;
  heat_unit: string | null; captured_at: string; previous_rank: number | null;
  rank_change: number | null; heat_change: string | null;
  comparison_captured_at: string | null; is_new: boolean | null;
};
export type Platform = {
  platform_key: string; platform_name: string; integration_status: string;
  available: boolean; verified_at: string | null; verification_note: string | null;
};
export type Task = {
  id: string; source_id: string; trigger: string; status: string; attempt: number;
  started_at: string | null; finished_at: string | null; next_retry_at: string | null;
  items_seen: number; items_created: number; safe_error_code: string | null; created_at: string;
};
export type Log = {
  id: string; task_id: string; level: string; phase: string;
  safe_error_code: string | null; safe_message: string | null; occurred_at: string;
  http_status: number | null; elapsed_ms: number | null;
};
export const statusName: Record<string, string> = {
  queued: '排队中', running: '运行中', succeeded: '成功', partial: '部分完成',
  failed: '失败', cancelled: '已取消', unknown: '中断待确认',
};
export const message = (error: unknown) => error instanceof Error ? error.message : '请求未完成，请重试。';
export class RequestError extends Error {
  constructor(public status: number, detail: string) {super(detail);}
}
export const time = (value: string | null) => value ? new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', dateStyle: 'medium', timeStyle: 'short',
}).format(new Date(value)) : '—';

export async function request<T>(path: string, method = 'GET', body?: object, signal?: AbortSignal): Promise<T> {
  const headers: Record<string, string> = {};
  if (method !== 'GET') {
    const tokenResponse = await fetch('/api/v1/auth/csrf', {credentials: 'same-origin', cache: 'no-store', signal});
    if (!tokenResponse.ok) throw Error('登录已失效或无法取得操作凭据，请重新登录后重试。');
    headers['X-CSRF-Token'] = (await tokenResponse.json()).data.token;
  }
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  const response = await fetch('/api/v1/news' + path, {
    method, headers, credentials: 'same-origin', cache: 'no-store', signal,
    ...(body !== undefined ? {body: JSON.stringify(body)} : {}),
  });
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new RequestError(response.status, data?.error?.message || '请求未完成（' + response.status + '）。');
  if (!data || !('data' in data)) throw Error('服务返回格式不正确，请刷新后重试。');
  return data.data as T;
}

export function useData<T>(path: string, revision: number) {
  const [state, setState] = useState<{data: T | null; loading: boolean; error: string}>({
    data: null, loading: true, error: '',
  });
  useEffect(() => {
    const controller = new AbortController();
    setState({data: null, loading: true, error: ''});
    request<T>(path, 'GET', undefined, controller.signal).then(data => {
      if (!controller.signal.aborted) setState({data, loading: false, error: ''});
    }).catch(error => {
      if (!controller.signal.aborted) setState({data: null, loading: false, error: message(error)});
    });
    return () => controller.abort();
  }, [path, revision]);
  return state;
}

export function Pager({page, total, set, size = 20}: {
  page: number; total: number; set: (n: number) => void; size?: number;
}) {
  const pages = Math.max(1, Math.ceil(total / size));
  return <div className="actions news-pager"><small>共 {total} 条 · 第 {page}/{pages} 页</small>
    <button disabled={page <= 1} onClick={() => set(page - 1)}>上一页</button>
    <button disabled={page >= pages} onClick={() => set(page + 1)}>下一页</button></div>;
}

export function State({loading, error, empty}: {loading: boolean; error: string; empty: boolean}) {
  if (loading) return <p role="status">正在读取新闻数据…</p>;
  if (error) return <p role="alert">{error}</p>;
  return empty ? <p className="news-empty" role="status">暂无匹配记录。请先配置并验证获准的新闻来源。</p> : null;
}

// Input dates are explicitly Shanghai civil dates, independent of OS/browser zone.
export function dateWindow(day: string, prefix: 'seen' | 'captured') {
  if (!day) return {};
  const next = new Date(day + 'T00:00:00Z');
  next.setUTCDate(next.getUTCDate() + 1);
  return {
    [prefix + '_after']: day + 'T00:00:00+08:00',
    [prefix + '_before']: next.toISOString().slice(0, 10) + 'T00:00:00+08:00',
  };
}
