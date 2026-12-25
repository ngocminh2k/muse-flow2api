import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import {
  Activity,
  ArrowDown,
  ArrowRight,
  ArrowUp,
  CheckCircle2,
  Clock,
  Cpu,
  ExternalLink,
  Flame,
  Layers,
  Play,
  RefreshCw,
  RotateCcw,
  Search,
  Sparkles,
  Trash2,
  XCircle,
} from "lucide-react"
import { toast } from "sonner"
import type { ConfirmState } from "@/components/ConfirmDialog"
import { PaginationBar } from "@/components/PaginationBar"
import { StatCard } from "@/components/StatCard"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import type { ApiFn } from "@/lib/api"
import { translateServerMessage, type TextKey } from "@/lib/i18n"
import type { Account, AdminQueueResponse, Lang, TaskItem } from "@/lib/types"
import { fmtBytes, fmtTime } from "@/lib/utils"

interface TasksTabProps {
  tasks: TaskItem[]
  accounts: Account[]
  lang: Lang
  api: ApiFn
  tr: (key: TextKey, vars?: Record<string, string | number>) => string
  onRefresh: () => Promise<void> | void
  onConfirm: (cfg: ConfirmState) => void
}

function normStatus(st?: string): string {
  if (st === "completed" || st === "succeeded") return "succeeded"
  if (st === "processing" || st === "running") return "processing"
  if (st === "queued" || st === "pending") return "queued"
  if (st === "failed" || st === "error") return "failed"
  return st || ""
}

function taskSource(item: TaskItem): "flow" | "muse" {
  if (item.source === "flow") return "flow"
  if (item.source === "muse") return "muse"
  if (item.model?.startsWith("flow-") || item.profile) return "flow"
  return "muse"
}

export function TasksTab({ tasks, accounts, lang, api, tr, onRefresh, onConfirm }: TasksTabProps) {
  const [search, setSearch] = useState("")
  const [statusFilter, setStatusFilter] = useState("all")
  const [kindFilter, setKindFilter] = useState("all")
  const [sourceFilter, setSourceFilter] = useState("all")
  const [dateFrom, setDateFrom] = useState("")
  const [dateTo, setDateTo] = useState("")
  const [sortDesc, setSortDesc] = useState(true)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)
  const [nowSec, setNowSec] = useState(() => Date.now() / 1000)
  const [queueData, setQueueData] = useState<AdminQueueResponse | null>(null)
  const prevActiveCountRef = useRef(0)

  const loadQueue = useCallback(async () => {
    try {
      const data = await api<AdminQueueResponse>("/admin/queue")
      setQueueData(data)
      const activeCount = data.active_requests?.length || 0
      if (prevActiveCountRef.current > 0 && activeCount !== prevActiveCountRef.current) {
        void onRefresh()
      }
      prevActiveCountRef.current = activeCount
    } catch {
      // Non-fatal: keep last snapshot
    }
  }, [api, onRefresh])

  const liveRequests = queueData?.active_requests || []
  const liveRunning = liveRequests.filter((r) => normStatus(r.status) === "processing").length
  const liveQueued = liveRequests.filter((r) => normStatus(r.status) === "queued").length

  useEffect(() => {
    void loadQueue()
  }, [loadQueue])

  useEffect(() => {
    const intervalMs = liveRequests.length > 0 ? 2500 : 5000
    const id = window.setInterval(() => {
      if (!document.hidden) void loadQueue()
    }, intervalMs)
    return () => window.clearInterval(id)
  }, [loadQueue, liveRequests.length])

  const stats = useMemo(() => {
    let done = 0, run = 0, queue = 0, fail = 0
    for (const item of tasks) {
      const s = normStatus(item.status)
      if (s === "succeeded") done++
      else if (s === "processing") run++
      else if (s === "queued") queue++
      else if (s === "failed") fail++
    }
    return { total: tasks.length, done, run, queue, fail }
  }, [tasks])

  const hasActiveTasks = stats.run + stats.queue + liveRequests.length > 0
  useEffect(() => {
    if (!hasActiveTasks) return
    setNowSec(Date.now() / 1000)
    const id = window.setInterval(() => setNowSec(Date.now() / 1000), 1000)
    return () => window.clearInterval(id)
  }, [hasActiveTasks])

  const hasFilter = Boolean(
    search.trim() || statusFilter !== "all" || kindFilter !== "all" || sourceFilter !== "all" || dateFrom || dateTo
  )

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase()
    const fromTs = dateFrom ? new Date(`${dateFrom}T00:00:00`).getTime() / 1000 : 0
    const toTs = dateTo ? new Date(`${dateTo}T23:59:59`).getTime() / 1000 : 0
    const list = tasks.filter((item) => {
      if (statusFilter !== "all" && normStatus(item.status) !== statusFilter) return false
      if (kindFilter !== "all" && item.kind !== kindFilter) return false
      if (sourceFilter !== "all" && taskSource(item) !== sourceFilter) return false
      if (fromTs && (item.created_at || 0) < fromTs) return false
      if (toTs && (item.created_at || 0) > toTs) return false
      if (q) {
        const hay = `${item.id || ""} ${item.model || ""} ${item.profile || ""} ${item.prompt || ""} ${item.account || ""} ${item.error || ""}`.toLowerCase()
        if (!hay.includes(q)) return false
      }
      return true
    })
    return list.sort((a, b) => (sortDesc ? (b.created_at || 0) - (a.created_at || 0) : (a.created_at || 0) - (b.created_at || 0)))
  }, [tasks, search, statusFilter, kindFilter, sourceFilter, dateFrom, dateTo, sortDesc])

  const pages = Math.max(1, Math.ceil(filtered.length / pageSize))
  const safePage = Math.min(page, pages)
  const slice = filtered.slice((safePage - 1) * pageSize, safePage * pageSize)

  const renderDuration = (task: TaskItem) => {
    if (task.total_elapsed == null && task.queue_elapsed == null) {
      return task.elapsed != null ? `${task.elapsed}s` : ""
    }
    const total = task.total_elapsed ?? Math.max(0, nowSec - (task.created_at || 0))
    const queue = task.status === "queued" ? total : task.queue_elapsed || 0
    const gen = task.elapsed ?? (task.status === "processing" ? Math.max(0, total - queue) : 0)
    return (
      <div className="space-y-0.5 font-mono text-[11px] tabular-nums whitespace-nowrap">
        <div>{`${tr("dur_queue")} ${queue.toFixed(1)}s`}</div>
        <div>{`${tr("dur_gen")} ${gen.toFixed(1)}s`}</div>
        <div className="text-muted-foreground">{`${tr("dur_total")} ${total.toFixed(1)}s`}</div>
      </div>
    )
  }

  const flowQ = queueData?.flow
  const museQ = queueData?.muse
  const flowPool = flowQ?.pool
  const flowSpaces = flowQ?.spaces
  const flowProfiles = useMemo(() => {
    const names = new Set<string>([
      ...Object.keys(flowPool?.active_by_profile || {}),
      ...Object.keys(flowSpaces?.warm_spaces_by_profile || {}),
      ...Object.keys(flowPool?.cooldown_by_profile || {}),
    ])
    return Array.from(names).sort((a, b) => a.localeCompare(b))
  }, [flowPool, flowSpaces])

  const handleRefreshAll = async () => {
    await Promise.all([loadQueue(), Promise.resolve(onRefresh())])
  }

  return (
    <div className="space-y-4">
      {/* Live API Queue Monitor */}
      <div className="rounded-xl border bg-card shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b px-4 py-3">
          <div className="flex items-center gap-2">
            <Activity className={`size-4 ${liveRequests.length > 0 ? "text-emerald-500 animate-pulse" : "text-muted-foreground"}`} />
            <h3 className="text-sm font-semibold">{tr("queue_live_title")}</h3>
            <Badge variant={liveRequests.length > 0 ? "info" : "secondary"}>
              {tr("queue_live_badge", { active: liveRunning, queued: liveQueued })}
            </Badge>
          </div>
          <Button type="button" variant="outline" size="xs" onClick={() => void handleRefreshAll()}>
            <RefreshCw className="size-3" />
            {tr("btn_refresh")}
          </Button>
        </div>

        <div className="grid grid-cols-1 gap-3 p-4 md:grid-cols-2">
          {/* Google Flow Bridge Live Card */}
          <div className="rounded-lg border bg-muted/20 p-3 space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-xs font-semibold">
                <Sparkles className="size-3.5 text-blue-500" />
                <span>{tr("queue_flow_title")}</span>
              </div>
              <Badge variant={flowQ?.available ? "success" : "destructive"}>
                {flowQ?.available ? tr("queue_online") : tr("queue_offline")}
              </Badge>
            </div>
            {flowQ?.available && flowPool && flowSpaces ? (
              <>
                <div className="grid grid-cols-4 gap-2 text-center">
                  <div className="rounded-md bg-background/80 border px-2 py-1.5">
                    <div className="text-[10px] text-muted-foreground">{tr("queue_slots")}</div>
                    <div className="font-mono text-xs font-semibold tabular-nums">
                      {flowPool.active_total}/{flowPool.max_concurrency}
                    </div>
                  </div>
                  <div className="rounded-md bg-background/80 border px-2 py-1.5">
                    <div className="text-[10px] text-muted-foreground">{tr("queue_waiting")}</div>
                    <div className="font-mono text-xs font-semibold tabular-nums">
                      {flowPool.waiting}/{flowPool.max_queue}
                    </div>
                  </div>
                  <div className="rounded-md bg-background/80 border px-2 py-1.5">
                    <div className="text-[10px] text-muted-foreground">{tr("queue_warm_spaces")}</div>
                    <div className="font-mono text-xs font-semibold tabular-nums inline-flex items-center gap-1">
                      <Flame className="size-3 text-amber-500" />
                      {flowSpaces.warm_spaces_total + flowSpaces.checked_out_spaces}
                    </div>
                  </div>
                  <div className="rounded-md bg-background/80 border px-2 py-1.5">
                    <div className="text-[10px] text-muted-foreground">{tr("queue_reused")}</div>
                    <div className="font-mono text-xs font-semibold tabular-nums">
                      {flowSpaces.stats.spaces_reused}
                    </div>
                  </div>
                </div>
                {flowProfiles.length > 0 && (
                  <div className="flex flex-wrap gap-1.5 pt-0.5">
                    {flowProfiles.map((name) => {
                      const act = flowPool.active_by_profile?.[name] || 0
                      const warm = flowSpaces.warm_spaces_by_profile?.[name] || 0
                      const cool = flowPool.cooldown_by_profile?.[name] || 0
                      return (
                        <Badge
                          key={name}
                          variant={cool > 0 ? "warning" : act > 0 ? "info" : "secondary"}
                          className="font-mono text-[10px]"
                        >
                          {name}
                          {act > 0 ? ` · ${act}/${flowPool.max_per_profile}` : ""}
                          {warm > 0 ? ` · warm:${warm}` : ""}
                          {cool > 0 ? ` · ${tr("queue_cooldown", { s: Math.ceil(cool) })}` : ""}
                        </Badge>
                      )
                    })}
                  </div>
                )}
              </>
            ) : (
              <div className="text-xs text-muted-foreground truncate" title={flowQ?.error || ""}>
                {flowQ?.error || tr("queue_offline")}
              </div>
            )}
          </div>

          {/* Muse Engine Live Card */}
          <div className="rounded-lg border bg-muted/20 p-3 space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-1.5 text-xs font-semibold">
                <Cpu className="size-3.5 text-purple-500" />
                <span>{tr("queue_muse_title")}</span>
              </div>
              <Badge variant={(museQ?.accounts || 0) > 0 ? "success" : "secondary"}>
                {`${museQ?.accounts ?? accounts.length} acc`}
              </Badge>
            </div>
            <div className="grid grid-cols-3 gap-2 text-center">
              <div className="rounded-md bg-background/80 border px-2 py-1.5">
                <div className="text-[10px] text-muted-foreground">{tr("queue_slots")}</div>
                <div className="font-mono text-xs font-semibold tabular-nums">
                  {museQ ? `${museQ.processing_tasks + museQ.rust_active_tasks}/${museQ.max_concurrency}` : "—"}
                </div>
              </div>
              <div className="rounded-md bg-background/80 border px-2 py-1.5">
                <div className="text-[10px] text-muted-foreground">{tr("queue_waiting")}</div>
                <div className="font-mono text-xs font-semibold tabular-nums">
                  {museQ ? museQ.queued_tasks : "—"}
                </div>
              </div>
              <div className="rounded-md bg-background/80 border px-2 py-1.5">
                <div className="text-[10px] text-muted-foreground">{tr("queue_muse_idle_acc")}</div>
                <div className="font-mono text-xs font-semibold tabular-nums">
                  {museQ ? `${museQ.idle_image_accounts} / ${museQ.idle_video_accounts}` : "—"}
                </div>
              </div>
            </div>
          </div>
        </div>

        {/* Live Active & Queued Requests Table */}
        {liveRequests.length === 0 ? (
          <div className="border-t px-4 py-3 text-xs text-muted-foreground">
            {tr("queue_live_idle")}
          </div>
        ) : (
          <div className="border-t max-h-[280px] overflow-auto">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="w-10">{tr("queue_col_pos")}</TableHead>
                  <TableHead>{tr("col_task")}</TableHead>
                  <TableHead>{tr("queue_col_model")}</TableHead>
                  <TableHead>{tr("queue_col_worker")}</TableHead>
                  <TableHead>{tr("col_status")}</TableHead>
                  <TableHead>{tr("col_duration")}</TableHead>
                  <TableHead>{tr("col_prompt")}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {liveRequests.map((req, idx) => {
                  const running = normStatus(req.status) === "processing"
                  const created = req.created_at || nowSec
                  const total = Math.max(0, nowSec - created)
                  const qWait = running
                    ? (req.queue_elapsed ?? (req.started_at ? Math.max(0, req.started_at - created) : 0))
                    : total
                  const genTime = running ? Math.max(0, total - qWait) : 0
                  const accLabel = req.account ? accounts.find((a) => a.id === req.account)?.label || req.account : null
                  return (
                    <TableRow key={req.id}>
                      <TableCell className="font-mono text-[11px] text-muted-foreground">
                        {idx + 1}
                      </TableCell>
                      <TableCell className="font-mono text-[11px] whitespace-nowrap">
                        {req.id}
                      </TableCell>
                      <TableCell className="whitespace-nowrap">
                        <div className="flex items-center gap-1">
                          <Badge variant={req.kind === "video" ? "info" : "purple"}>
                            {req.kind === "video" ? tr("kind_video") : tr("kind_image")}
                          </Badge>
                          <span className="font-mono text-[11px] text-muted-foreground">{req.model}</span>
                        </div>
                      </TableCell>
                      <TableCell className="font-mono text-[11px] whitespace-nowrap">
                        {req.profile || accLabel || "auto"}
                      </TableCell>
                      <TableCell>
                        <Badge variant={running ? "info" : "warning"}>
                          {running ? tr("status_processing") : tr("status_queued")}
                        </Badge>
                      </TableCell>
                      <TableCell className="font-mono text-[11px] tabular-nums whitespace-nowrap">
                        {running
                          ? `${tr("dur_queue")} ${qWait.toFixed(0)}s · ${tr("dur_gen")} ${genTime.toFixed(0)}s`
                          : `${tr("dur_queue")} ${qWait.toFixed(0)}s`}
                      </TableCell>
                      <TableCell className="max-w-[260px]">
                        <div className="truncate text-xs" title={req.prompt || ""}>
                          {req.prompt || ""}
                        </div>
                      </TableCell>
                    </TableRow>
                  )
                })}
              </TableBody>
            </Table>
          </div>
        )}
      </div>

      {/* Historical Stats */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
        <StatCard label={tr("stat_total")} value={stats.total} icon={Layers} tone="info" />
        <StatCard label={tr("stat_done")} value={stats.done} icon={CheckCircle2} tone="success" />
        <StatCard label={tr("stat_running")} value={stats.run} icon={Play} tone="purple" />
        <StatCard label={tr("stat_queued")} value={stats.queue} icon={Clock} tone="warning" />
        <StatCard label={tr("stat_failed")} value={stats.fail} icon={XCircle} tone="danger" />
      </div>

      <div className="rounded-xl border bg-card shadow-xs">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b px-4 py-3">
          <div className="flex flex-wrap items-center gap-2 flex-1">
            <div className="relative flex-1 max-w-xs min-w-[170px]">
              <Search className="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-muted-foreground" />
              <Input
                value={search}
                onChange={(e) => {
                  setSearch(e.target.value)
                  setPage(1)
                }}
                placeholder={tr("search_tasks")}
                className="h-8 pl-8 text-xs"
              />
            </div>

            <Select value={statusFilter} onValueChange={(v) => { setStatusFilter(v); setPage(1) }}>
              <SelectTrigger size="sm" className="w-auto min-w-[156px]">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">{tr("filter_status_all")}</SelectItem>
                <SelectItem value="succeeded">{tr("status_succeeded")}</SelectItem>
                <SelectItem value="processing">{tr("status_processing")}</SelectItem>
                <SelectItem value="queued">{tr("status_queued")}</SelectItem>
                <SelectItem value="failed">{tr("status_failed")}</SelectItem>
              </SelectContent>
            </Select>

            <Select value={kindFilter} onValueChange={(v) => { setKindFilter(v); setPage(1) }}>
              <SelectTrigger size="sm" className="w-auto min-w-[120px]">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">{tr("filter_kind_all")}</SelectItem>
                <SelectItem value="video">{tr("kind_video")}</SelectItem>
                <SelectItem value="image">{tr("kind_image")}</SelectItem>
              </SelectContent>
            </Select>

            <Select value={sourceFilter} onValueChange={(v) => { setSourceFilter(v); setPage(1) }}>
              <SelectTrigger size="sm" className="w-auto min-w-[132px]">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="all">{tr("filter_source_all")}</SelectItem>
                <SelectItem value="flow">{tr("source_flow")}</SelectItem>
                <SelectItem value="muse">{tr("source_muse")}</SelectItem>
              </SelectContent>
            </Select>

            <div className="flex items-center gap-1.5">
              <Input
                type="date"
                value={dateFrom}
                onChange={(e) => { setDateFrom(e.target.value); setPage(1) }}
                className="h-8 w-[132px] text-xs"
              />
              <ArrowRight className="size-3.5 text-muted-foreground shrink-0" />
              <Input
                type="date"
                value={dateTo}
                onChange={(e) => { setDateTo(e.target.value); setPage(1) }}
                className="h-8 w-[132px] text-xs"
              />
            </div>

            {hasFilter && (
              <Button
                type="button"
                variant="ghost"
                size="xs"
                onClick={() => {
                  setSearch("")
                  setStatusFilter("all")
                  setKindFilter("all")
                  setSourceFilter("all")
                  setDateFrom("")
                  setDateTo("")
                  setPage(1)
                }}
              >
                <RotateCcw className="size-3" />
                {tr("btn_reset")}
              </Button>
            )}
          </div>

          <div className="flex items-center gap-1.5">
            <Button type="button" variant="outline" size="sm" onClick={() => void handleRefreshAll()}>
              <RefreshCw className="size-3.5" />
              {tr("btn_refresh")}
            </Button>
            <Button
              type="button"
              variant="destructive"
              size="sm"
              onClick={() =>
                onConfirm({
                  title: tr("confirm_title"),
                  message: tr("confirm_clear_tasks"),
                  confirmLabel: tr("btn_clear_all"),
                  cancelLabel: tr("btn_cancel"),
                  destructive: true,
                  onConfirm: async () => {
                    await api("/admin/tasks/clear", { method: "POST", body: { keep: 0 } })
                    toast.success(tr("toast_deleted"))
                    await handleRefreshAll()
                  },
                })
              }
            >
              <Trash2 className="size-3.5" />
              {tr("btn_clear_all")}
            </Button>
          </div>
        </div>

        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>{tr("col_task")}</TableHead>
              <TableHead>{tr("col_type")}</TableHead>
              <TableHead>{tr("col_prompt")}</TableHead>
              <TableHead>{tr("col_status")}</TableHead>
              <TableHead>{tr("col_duration")}</TableHead>
              <TableHead>
                <button
                  type="button"
                  onClick={() => setSortDesc((v) => !v)}
                  className="inline-flex items-center gap-1 hover:text-foreground cursor-pointer"
                >
                  <span>{tr("col_created")}</span>
                  {sortDesc ? <ArrowDown className="size-3" /> : <ArrowUp className="size-3" />}
                </button>
              </TableHead>
              <TableHead>{tr("col_result")}</TableHead>
              <TableHead className="text-right">{tr("col_actions")}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody data-testid="tasks-tbody">
            {!tasks.length ? (
              <TableRow>
                <TableCell colSpan={8} className="py-12 text-center text-muted-foreground">
                  {tr("empty_tasks")}
                </TableCell>
              </TableRow>
            ) : !slice.length ? (
              <TableRow>
                <TableCell colSpan={8} className="py-12 text-center text-muted-foreground">
                  {tr("empty_filtered")}
                </TableCell>
              </TableRow>
            ) : (
              slice.map((item) => {
                const norm = normStatus(item.status)
                const variant =
                  norm === "succeeded"
                    ? "success"
                    : norm === "failed"
                      ? "destructive"
                      : norm === "processing"
                        ? "info"
                        : "warning"
                const statusLabel =
                  norm === "succeeded"
                    ? tr("status_succeeded")
                    : norm === "failed"
                      ? tr("status_failed")
                      : norm === "processing"
                        ? tr("status_processing")
                        : norm === "queued"
                          ? tr("status_queued")
                          : item.status
                const src = taskSource(item)
                const accLabel = accounts.find((a) => a.id === item.account)?.label
                const accDisplay = item.profile
                  ? `Flow: ${item.profile}`
                  : accLabel
                    ? `${accLabel} (${item.account})`
                    : item.account || ""
                const resBytes = item.result?.bytes ?? item.result?.size

                return (
                  <TableRow key={item.id}>
                    <TableCell className="font-mono">
                      <div className="font-medium text-foreground">{item.id}</div>
                      {accDisplay && (
                        <div className="text-[10px] text-muted-foreground mt-0.5">
                          {item.profile ? accDisplay : `${accDisplay}, #${item.attempt || 1}`}
                        </div>
                      )}
                    </TableCell>
                    <TableCell>
                      <div className="flex flex-col items-start gap-1">
                        <Badge variant={item.kind === "video" ? "info" : "purple"}>
                          {item.kind === "video" ? tr("kind_video") : tr("kind_image")}
                        </Badge>
                        <span className="font-mono text-[10px] text-muted-foreground">
                          {item.model || (src === "flow" ? `flow-${item.kind}` : `muse-${item.kind}`)}
                        </span>
                      </div>
                    </TableCell>
                    <TableCell className="max-w-[260px]">
                      <div className="truncate" title={item.prompt || ""}>
                        {item.prompt || ""}
                      </div>
                    </TableCell>
                    <TableCell>
                      <Badge variant={variant}>{statusLabel}</Badge>
                    </TableCell>
                    <TableCell>{renderDuration(item)}</TableCell>
                    <TableCell className="font-mono text-[11px] text-muted-foreground whitespace-nowrap">
                      {fmtTime(item.created_at)}
                    </TableCell>
                    <TableCell className="max-w-[220px]">
                      {item.result?.url ? (
                        <div className="flex items-center gap-2">
                          <a
                            href={item.result.url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-center gap-1 text-blue-500 hover:underline whitespace-nowrap"
                          >
                            {tr("view_result")}
                            <ExternalLink className="size-3" />
                          </a>
                          {resBytes ? (
                            <span className="font-mono text-[11px] text-muted-foreground">
                              {fmtBytes(resBytes)}
                            </span>
                          ) : null}
                        </div>
                      ) : item.error ? (
                        <span className="text-red-500 break-words line-clamp-2" title={translateServerMessage(item.error, lang)}>
                          {translateServerMessage(item.error, lang)}
                        </span>
                      ) : null}
                    </TableCell>
                    <TableCell className="text-right">
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon-xs"
                        className="text-red-500 hover:text-red-500 hover:bg-red-500/10"
                        onClick={async () => {
                          try {
                            await api(`/admin/tasks/${encodeURIComponent(item.id)}`, { method: "DELETE" })
                            await handleRefreshAll()
                          } catch (err) {
                            toast.error(err instanceof Error ? err.message : "Error")
                          }
                        }}
                        title={tr("btn_delete")}
                      >
                        <Trash2 className="size-3.5" />
                      </Button>
                    </TableCell>
                  </TableRow>
                )
              })
            )}
          </TableBody>
        </Table>

        <div className="border-t px-4 py-2.5">
          <PaginationBar
            total={filtered.length}
            allTotal={tasks.length}
            hasFilter={hasFilter}
            page={safePage}
            pageSize={pageSize}
            pageSizes={[10, 20, 50]}
            onPageChange={setPage}
            onPageSizeChange={(s) => {
              setPageSize(s)
              setPage(1)
            }}
            formatTotal={(shown, total, f) =>
              f ? tr("pager_filtered", { shown, total }) : tr("pager_total", { total })
            }
            formatPerPage={(n) => tr("per_page", { n })}
          />
        </div>
      </div>
    </div>
  )
}
