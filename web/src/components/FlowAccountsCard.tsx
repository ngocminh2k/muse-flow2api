import { useCallback, useEffect, useRef, useState } from "react"
import { Coins, RefreshCw } from "lucide-react"
import { toast } from "sonner"
import { InfoHint } from "@/components/InfoHint"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Switch } from "@/components/ui/switch"
import type { ApiFn } from "@/lib/api"
import { translateServerMessage, type TextKey } from "@/lib/i18n"
import type { Lang } from "@/lib/types"

interface FlowProfile {
  id: string | null
  name: string
  selected: boolean
  missing: boolean
  credits?: number | null
  credits_limit?: number | null
  credits_reset_at?: number | null
  credits_checked_at?: number | null
  credits_error?: string | null
}

interface FlowSettings {
  remove_logo: boolean
  accept_terms: boolean
}

interface FlowConfig {
  max_concurrency: number
  max_per_profile: number
  max_queue: number
  active_total: number
  waiting: number
  bridge_online: boolean
  applied_live?: boolean
}

const SWITCHES = [
  { key: "remove_logo", label: "flow_remove_logo_label", desc: "flow_remove_logo_desc" },
  { key: "accept_terms", label: "flow_accept_terms_label", desc: "flow_accept_terms_desc" },
] as const

interface FlowAccountsCardProps {
  api: ApiFn
  lang: Lang
  tr: (key: TextKey) => string
}

export function FlowAccountsCard({ api, lang, tr }: FlowAccountsCardProps) {
  const [profiles, setProfiles] = useState<FlowProfile[] | null>(null)
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)
  const [checkingCredits, setCheckingCredits] = useState(false)
  const seq = useRef(0) // a slow poll must not overwrite a newer answer
  const [settings, setSettings] = useState<FlowSettings | null>(null)
  const [savingSettings, setSavingSettings] = useState(false)
  const settingsSeq = useRef(0)
  const [flowConfig, setFlowConfig] = useState<FlowConfig | null>(null)
  const [maxConcDraft, setMaxConcDraft] = useState("")
  const [perProfileDraft, setPerProfileDraft] = useState("")
  const [savingConfig, setSavingConfig] = useState(false)
  const configSeq = useRef(0)
  const configDirtyRef = useRef(false)

  const request = useCallback(
    async (body?: { selected: string[] }) => {
      const mine = ++seq.current
      const res = await api<{ profiles: FlowProfile[] }>("/admin/flow/profiles", body ? { method: "PUT", body } : {})
      if (mine !== seq.current) return
      setProfiles(res.profiles)
      setError("")
    },
    [api]
  )

  // Saved by the app, so it loads even when the bridge is down.
  const requestSettings = useCallback(
    async (body?: Partial<FlowSettings>) => {
      const mine = ++settingsSeq.current
      const res = await api<FlowSettings>("/admin/flow/settings", body ? { method: "PUT", body } : {})
      if (mine === settingsSeq.current) setSettings(res)
    },
    [api]
  )

  const requestConfig = useCallback(
    async (body?: { max_concurrency?: number; max_per_profile?: number }) => {
      const mine = ++configSeq.current
      const res = await api<FlowConfig>("/admin/flow/config", body ? { method: "PUT", body } : {})
      if (mine !== configSeq.current) return res
      setFlowConfig(res)
      if (body || !configDirtyRef.current) {
        setMaxConcDraft(String(res.max_concurrency))
        setPerProfileDraft(String(res.max_per_profile))
        configDirtyRef.current = false
      }
      return res
    },
    [api]
  )

  const saveConfig = async () => {
    const mc = Number.parseInt(maxConcDraft, 10)
    const mp = Number.parseInt(perProfileDraft, 10)
    if (!Number.isInteger(mc) || mc < 1 || mc > 32 || !Number.isInteger(mp) || mp < 1 || mp > 16) return
    setSavingConfig(true)
    try {
      const res = await requestConfig({ max_concurrency: mc, max_per_profile: mp })
      toast.success(tr(res?.applied_live ? "flow_config_saved" : "flow_config_saved_offline"))
    } catch (err) {
      toast.error(err instanceof Error ? translateServerMessage(err.message, lang) : "Error")
    } finally {
      setSavingConfig(false)
    }
  }

  const saveSetting = async (body: Partial<FlowSettings>) => {
    setSavingSettings(true)
    try {
      await requestSettings(body) // the switch only moves once the server saved it
    } catch (err) {
      toast.error(err instanceof Error ? translateServerMessage(err.message, lang) : "Error")
    } finally {
      setSavingSettings(false)
    }
  }

  const refresh = useCallback(() => {
    requestSettings().catch(() => setSettings(null)) // unknown: the switches are disabled
    requestConfig().catch(() => setFlowConfig(null))
    request().catch((err) => {
      setProfiles(null) // never show a stale list
      setError(err instanceof Error ? err.message : "Error")
    })
  }, [request, requestConfig, requestSettings])

  const checkCredits = async () => {
    setCheckingCredits(true)
    try {
      const mine = ++seq.current
      const res = await api<{ profiles: FlowProfile[] }>("/admin/flow/credits", { method: "POST" })
      if (mine !== seq.current) return
      setProfiles(res.profiles)
      setError("")
      toast.success(tr("flow_credits_checked"))
    } catch (err) {
      toast.error(err instanceof Error ? translateServerMessage(err.message, lang) : "Error")
    } finally {
      setCheckingCredits(false)
    }
  }

  // The card only exists while its tab is open: reload on open, on focus and every 15s.
  useEffect(() => {
    refresh()
    const timer = window.setInterval(() => {
      if (!document.hidden) refresh()
    }, 15000)
    window.addEventListener("focus", refresh)
    return () => {
      window.clearInterval(timer)
      window.removeEventListener("focus", refresh)
    }
  }, [refresh])

  const toggle = async (id: string, on: boolean) => {
    if (!profiles) return
    setBusy(true)
    try {
      const selected = profiles.flatMap((p) => (p.id && (p.id === id ? on : p.selected) ? [p.id] : []))
      await request({ selected })
    } catch (err) {
      toast.error(err instanceof Error ? translateServerMessage(err.message, lang) : "Error")
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card data-testid="flow-accounts">
      <CardHeader className="flex flex-row items-center justify-between gap-2">
        <CardTitle className="flex items-center gap-2 text-sm">
          {tr("flow_accounts_title")}
          <InfoHint text={tr("flow_accounts_hint")} />
        </CardTitle>
        <div className="flex items-center gap-1.5">
          <Button
            type="button"
            variant="outline"
            size="xs"
            disabled={checkingCredits || !profiles?.some((p) => p.selected && !p.missing)}
            onClick={() => void checkCredits()}
          >
            <Coins className={`size-3 ${checkingCredits ? "animate-spin" : ""}`} />
            {tr("flow_accounts_check_credits")}
          </Button>
          <Button type="button" variant="ghost" size="xs" onClick={refresh}>
            <RefreshCw className="size-3" />
            {tr("flow_accounts_refresh")}
          </Button>
        </div>
      </CardHeader>
      <CardContent className="space-y-2 text-xs">
        {error && (
          <p className="text-destructive">
            {tr("flow_accounts_unavailable")}: {translateServerMessage(error, lang)}
          </p>
        )}
        <div className="flex flex-wrap gap-x-5 gap-y-2">
          {profiles?.map((p) => (
            <label key={p.id ?? p.name} className="flex items-center gap-2 font-mono">
              <Checkbox
                checked={p.selected}
                disabled={busy || !p.id}
                onCheckedChange={(v) => p.id && void toggle(p.id, v === true)}
              />
              <span>{p.name}</span>
              {typeof p.credits === "number" && (
                <Badge
                  variant={p.credits <= 0 ? "destructive" : p.credits < 15 ? "warning" : "success"}
                  className="font-mono text-[10px] px-1.5 py-0"
                  title={
                    p.credits_limit
                      ? `${p.credits}/${p.credits_limit} credits (video: 360p=1cr/s, 720p=3cr/s)`
                      : `${p.credits} credits`
                  }
                >
                  {p.credits} cr
                </Badge>
              )}
              {p.credits == null && p.credits_error && !p.missing && (
                <Badge variant="warning" className="font-sans text-[10px] px-1.5 py-0" title={p.credits_error}>
                  {p.credits_error}
                </Badge>
              )}
              {p.missing && <span className="font-sans text-destructive">({tr("flow_accounts_missing")})</span>}
            </label>
          ))}
        </div>
        {profiles && !profiles.some((p) => p.selected && !p.missing) && (
          <p className="text-amber-700 dark:text-amber-300">{tr("flow_accounts_none")}</p>
        )}
        {SWITCHES.map(({ key, label, desc }) => (
          <div key={key} className="flex items-start justify-between gap-3 rounded-lg border bg-muted/20 p-3">
            <label htmlFor={`flow-${key}`} className="space-y-1 min-w-0">
              <div className="font-medium">{tr(label)}</div>
              <p className="text-[11px] text-muted-foreground leading-relaxed">{tr(desc)}</p>
            </label>
            <Switch
              id={`flow-${key}`}
              checked={settings?.[key] ?? false}
              disabled={!settings || savingSettings}
              onCheckedChange={(v) => void saveSetting({ [key]: v })}
              data-testid={`flow-${key}-switch`}
            />
          </div>
        ))}
        <div className="flex flex-wrap items-end justify-between gap-3 rounded-lg border bg-muted/20 p-3">
          <div className="space-y-1 min-w-0">
            <div className="flex items-center gap-2 font-medium">
              <span>{tr("flow_concurrency_label")}</span>
              {flowConfig && (
                <Badge
                  variant={flowConfig.bridge_online ? "success" : "secondary"}
                  className="font-mono text-[10px] px-1.5 py-0"
                >
                  {flowConfig.active_total}/{flowConfig.max_concurrency}
                </Badge>
              )}
            </div>
            <p className="text-[11px] text-muted-foreground leading-relaxed">{tr("flow_concurrency_desc")}</p>
          </div>
          <div className="flex items-end gap-2">
            <div className="space-y-1">
              <Label htmlFor="flow-max-concurrency" className="text-[11px]">
                {tr("flow_max_concurrency_label")}
              </Label>
              <Input
                id="flow-max-concurrency"
                type="number"
                min={1}
                max={32}
                value={maxConcDraft}
                disabled={!flowConfig || savingConfig}
                onChange={(e) => {
                  configDirtyRef.current = true
                  setMaxConcDraft(e.target.value)
                }}
                className="h-7 w-20 font-mono text-xs"
                data-testid="flow-max-concurrency-input"
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="flow-max-per-profile" className="text-[11px]">
                {tr("flow_max_per_profile_label")}
              </Label>
              <Input
                id="flow-max-per-profile"
                type="number"
                min={1}
                max={16}
                value={perProfileDraft}
                disabled={!flowConfig || savingConfig}
                onChange={(e) => {
                  configDirtyRef.current = true
                  setPerProfileDraft(e.target.value)
                }}
                className="h-7 w-20 font-mono text-xs"
                data-testid="flow-max-per-profile-input"
              />
            </div>
            <Button
              type="button"
              size="xs"
              disabled={
                !flowConfig ||
                savingConfig ||
                (Number.parseInt(maxConcDraft, 10) === flowConfig.max_concurrency &&
                  Number.parseInt(perProfileDraft, 10) === flowConfig.max_per_profile) ||
                !Number.isInteger(Number.parseInt(maxConcDraft, 10)) ||
                Number.parseInt(maxConcDraft, 10) < 1 ||
                Number.parseInt(maxConcDraft, 10) > 32 ||
                !Number.isInteger(Number.parseInt(perProfileDraft, 10)) ||
                Number.parseInt(perProfileDraft, 10) < 1 ||
                Number.parseInt(perProfileDraft, 10) > 16
              }
              onClick={() => void saveConfig()}
              data-testid="flow-config-apply"
            >
              {tr("flow_config_apply")}
            </Button>
          </div>
        </div>
      </CardContent>
    </Card>
  )
}
