import { useCallback, useEffect, useRef, useState } from "react"
import { RefreshCw } from "lucide-react"
import { toast } from "sonner"
import { InfoHint } from "@/components/InfoHint"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Checkbox } from "@/components/ui/checkbox"
import type { ApiFn } from "@/lib/api"
import { translateServerMessage, type TextKey } from "@/lib/i18n"
import type { Lang } from "@/lib/types"

interface FlowProfile {
  id: string | null
  name: string
  isDefault: boolean
  selected: boolean
  missing: boolean
}

interface FlowAccountsCardProps {
  api: ApiFn
  lang: Lang
  tr: (key: TextKey) => string
}

export function FlowAccountsCard({ api, lang, tr }: FlowAccountsCardProps) {
  const [profiles, setProfiles] = useState<FlowProfile[] | null>(null)
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)
  const seq = useRef(0) // a slow poll must not overwrite a newer answer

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

  const refresh = useCallback(() => {
    request().catch((err) => {
      setProfiles(null) // never show a stale list
      setError(err instanceof Error ? err.message : "Error")
    })
  }, [request])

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
      <CardHeader className="flex flex-row items-center justify-between">
        <CardTitle className="flex items-center gap-2 text-sm">
          {tr("flow_accounts_title")}
          <InfoHint text={tr("flow_accounts_hint")} />
        </CardTitle>
        <Button type="button" variant="ghost" size="xs" onClick={refresh}>
          <RefreshCw className="size-3" />
          {tr("flow_accounts_refresh")}
        </Button>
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
                disabled={busy || p.isDefault || !p.id}
                onCheckedChange={(v) => p.id && void toggle(p.id, v === true)}
              />
              {p.name}
              {p.isDefault && <span className="font-sans text-muted-foreground">({tr("flow_accounts_default")})</span>}
              {p.missing && <span className="font-sans text-destructive">({tr("flow_accounts_missing")})</span>}
            </label>
          ))}
        </div>
        {profiles && !profiles.some((p) => p.selected && !p.missing) && (
          <p className="text-amber-700 dark:text-amber-300">{tr("flow_accounts_none")}</p>
        )}
      </CardContent>
    </Card>
  )
}
