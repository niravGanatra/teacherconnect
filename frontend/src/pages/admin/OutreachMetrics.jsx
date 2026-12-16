/**
 * Super Admin Outreach Campaign Metrics Page
 * Mounted at /admin/outreach
 *
 * Shows full school outreach funnel (Sent -> Clicked -> Claimed), deliverability health,
 * hot drop-off leads (schools that opened their claim page but haven't finished yet),
 * performance by board & email domain type, 14-day trend, and recent activity feed.
 */
import { useState, useEffect } from 'react';
import { Link } from 'react-router-dom';
import { DashboardLayout } from '../../components/common/Sidebar';
import { outreachAPI } from '../../services/api';
import {
    EnvelopeIcon,
    CursorArrowRaysIcon,
    CheckBadgeIcon,
    ExclamationTriangleIcon,
    ShieldCheckIcon,
    ArrowPathIcon,
    FireIcon,
    NoSymbolIcon,
} from '@heroicons/react/24/outline';

const HEALTH_BADGE = {
    HEALTHY: 'bg-emerald-100 text-emerald-800 border-emerald-200',
    WARNING: 'bg-amber-100 text-amber-800 border-amber-200',
    CRITICAL: 'bg-red-100 text-red-800 border-red-200',
    PAUSED: 'bg-red-100 text-red-800 border-red-200',
};

const EVENT_BADGE = {
    SENT: 'bg-slate-100 text-slate-700',
    DELIVERED: 'bg-blue-50 text-blue-700',
    CLICKED_CLAIM: 'bg-purple-100 text-purple-800',
    ASSIST_REQUESTED: 'bg-indigo-100 text-indigo-800',
    CLAIMED: 'bg-emerald-100 text-emerald-800',
    UNSUBSCRIBED: 'bg-amber-100 text-amber-800',
    BOUNCED: 'bg-red-100 text-red-700',
    COMPLAINED: 'bg-red-200 text-red-900',
    FAILED: 'bg-rose-100 text-rose-700',
};

export default function OutreachMetrics() {
    const [data, setData] = useState(null);
    const [selectedCampaign, setSelectedCampaign] = useState('');
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState('');

    useEffect(() => {
        fetchMetrics(selectedCampaign);
    }, [selectedCampaign]);

    const fetchMetrics = async (campaignName = '') => {
        setLoading(true);
        setError('');
        try {
            const res = await outreachAPI.getAdminMetrics(campaignName);
            setData(res.data);
        } catch (err) {
            setError(err.response?.data?.detail || 'Failed to load outreach campaign metrics.');
        } finally {
            setLoading(false);
        }
    };

    const funnel = data?.funnel || {};
    const health = data?.health || {};
    const hygiene = data?.list_hygiene || {};

    return (
        <DashboardLayout>
            <div className="space-y-6">
                {/* Header */}
                <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
                    <div>
                        <div className="flex items-center gap-2.5">
                            <h1 className="text-2xl font-bold text-slate-900">Outreach Campaign Metrics</h1>
                            {health.status && (
                                <span
                                    className={`px-2.5 py-0.5 text-xs font-bold rounded-full border ${
                                        HEALTH_BADGE[health.status] || HEALTH_BADGE.HEALTHY
                                    }`}
                                >
                                    {health.status}
                                </span>
                            )}
                        </div>
                        <p className="text-sm text-slate-500 mt-1">
                            Deliverability health, click-to-claim funnel, board performance &amp; warm follow-up leads
                        </p>
                    </div>

                    <div className="flex items-center gap-2.5">
                        {data?.campaigns?.length > 0 && (
                            <select
                                value={selectedCampaign || data.selected_campaign || ''}
                                onChange={(e) => setSelectedCampaign(e.target.value)}
                                className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-700 focus:outline-none focus:ring-2 focus:ring-purple-500"
                            >
                                {data.campaigns.map((c) => (
                                    <option key={c.name} value={c.name}>
                                        {c.name} {c.is_paused ? '(PAUSED)' : ''}
                                    </option>
                                ))}
                            </select>
                        )}
                        <button
                            type="button"
                            onClick={() => fetchMetrics(selectedCampaign)}
                            disabled={loading}
                            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 transition cursor-pointer disabled:opacity-50"
                        >
                            <ArrowPathIcon className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
                            Refresh
                        </button>
                    </div>
                </div>

                {health.is_paused && (
                    <div className="rounded-xl bg-red-50 border border-red-200 p-4 flex items-start gap-3 text-sm text-red-800">
                        <ExclamationTriangleIcon className="w-5 h-5 text-red-600 flex-shrink-0 mt-0.5" />
                        <div>
                            <p className="font-bold">Campaign Auto-Paused by Safety Circuit Breaker</p>
                            <p className="mt-0.5">{health.pause_reason}</p>
                        </div>
                    </div>
                )}

                {error && (
                    <div className="rounded-xl bg-red-50 border border-red-200 p-4 text-sm text-red-700">
                        {error}
                    </div>
                )}

                {loading && !data ? (
                    <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 animate-pulse">
                        {[...Array(4)].map((_, i) => (
                            <div key={i} className="h-28 bg-slate-200 rounded-xl" />
                        ))}
                    </div>
                ) : (
                    <>
                        {/* Top Funnel KPI Cards */}
                        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
                            <div className="card p-5">
                                <div className="flex items-center justify-between mb-2">
                                    <span className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                                        Emails Sent
                                    </span>
                                    <EnvelopeIcon className="w-5 h-5 text-indigo-500" />
                                </div>
                                <p className="text-3xl font-bold text-slate-900">
                                    {(funnel.total_sent || 0).toLocaleString()}
                                </p>
                                <p className="text-xs text-slate-500 mt-1">
                                    Last 24h: <strong>{funnel.sent_24h || 0}</strong> · 7d: <strong>{funnel.sent_7d || 0}</strong>
                                </p>
                            </div>

                            <div className="card p-5">
                                <div className="flex items-center justify-between mb-2">
                                    <span className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                                        Claim Link Clicks
                                    </span>
                                    <CursorArrowRaysIcon className="w-5 h-5 text-purple-600" />
                                </div>
                                <p className="text-3xl font-bold text-slate-900">
                                    {(funnel.clicked || 0).toLocaleString()}
                                </p>
                                <p className="text-xs text-purple-700 font-semibold mt-1">
                                    CTR: {funnel.ctr_pct || 0}% · Hot drop-offs: {funnel.hot_dropoff_count || 0}
                                </p>
                            </div>

                            <div className="card p-5">
                                <div className="flex items-center justify-between mb-2">
                                    <span className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                                        Schools Claimed
                                    </span>
                                    <CheckBadgeIcon className="w-5 h-5 text-emerald-600" />
                                </div>
                                <p className="text-3xl font-bold text-emerald-700">
                                    {(funnel.claimed || 0).toLocaleString()}
                                </p>
                                <p className="text-xs text-slate-500 mt-1">
                                    Overall: <strong>{funnel.claim_rate_pct || 0}%</strong> · Click→Claim:{' '}
                                    <strong>{funnel.click_to_claim_pct || 0}%</strong>
                                </p>
                            </div>

                            <div className="card p-5">
                                <div className="flex items-center justify-between mb-2">
                                    <span className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                                        Deliverability Safety
                                    </span>
                                    <ShieldCheckIcon className="w-5 h-5 text-sky-600" />
                                </div>
                                <p className="text-sm font-semibold text-slate-800 mt-1">
                                    Bounce:{' '}
                                    <span className={health.bounce_rate_pct >= 2 ? 'text-red-600' : 'text-emerald-700'}>
                                        {health.bounce_rate_pct || 0}%
                                    </span>{' '}
                                    <span className="text-xs text-slate-400">(max {health.bounce_limit_pct || 3}%)</span>
                                </p>
                                <p className="text-sm font-semibold text-slate-800 mt-0.5">
                                    Spam:{' '}
                                    <span className={health.complaint_rate_pct >= 0.05 ? 'text-red-600' : 'text-emerald-700'}>
                                        {health.complaint_rate_pct || 0}%
                                    </span>{' '}
                                    <span className="text-xs text-slate-400">(max {health.complaint_limit_pct || 0.08}%)</span>
                                </p>
                                <p className="text-xs text-slate-500 mt-1">
                                    Unsubscribed: {funnel.unsubscribed || 0} ({funnel.unsubscribe_rate_pct || 0}%)
                                </p>
                            </div>
                        </div>

                        {/* List Hygiene Strip */}
                        <div className="card p-4 flex flex-wrap items-center justify-between gap-4 bg-slate-50/70">
                            <div className="flex flex-wrap items-center gap-5 text-xs">
                                <span className="font-semibold text-slate-700 uppercase tracking-wide">
                                    List Hygiene:
                                </span>
                                <span className="text-emerald-700 font-semibold">
                                    Verified Valid: {(hygiene.verified_valid || 0).toLocaleString()}
                                </span>
                                <span className="text-amber-700">
                                    Catch-All: {(hygiene.verified_catch_all || 0).toLocaleString()}
                                </span>
                                <span className="text-red-700 inline-flex items-center gap-1">
                                    <NoSymbolIcon className="w-3.5 h-3.5" />
                                    Suppressed: {(hygiene.total_suppressed || 0).toLocaleString()}
                                </span>
                                <span className="text-slate-600">
                                    Unclaimed Schools in DB: {(hygiene.remaining_unclaimed_schools || 0).toLocaleString()}
                                </span>
                            </div>
                        </div>

                        {/* Hot Leads: Clicked Claim Page But Didn't Submit Yet */}
                        <div className="card p-6">
                            <div className="flex items-center gap-2 mb-4">
                                <FireIcon className="w-5 h-5 text-orange-500" />
                                <h2 className="text-lg font-semibold text-slate-900">
                                    Hot Follow-Up Leads (Opened Claim Page, Not Yet Claimed)
                                </h2>
                            </div>
                            {data?.hot_leads?.length > 0 ? (
                                <div className="overflow-x-auto">
                                    <table className="min-w-full text-sm">
                                        <thead>
                                            <tr className="border-b border-slate-200 text-left text-xs font-semibold text-slate-500 uppercase">
                                                <th className="py-2 pr-4">School</th>
                                                <th className="py-2 pr-4">Board</th>
                                                <th className="py-2 pr-4">Location</th>
                                                <th className="py-2 pr-4">Email</th>
                                                <th className="py-2 pr-4 text-right">Clicks</th>
                                                <th className="py-2 text-right">Last Clicked</th>
                                            </tr>
                                        </thead>
                                        <tbody className="divide-y divide-slate-100">
                                            {data.hot_leads.map((lead, idx) => (
                                                <tr key={idx} className="hover:bg-slate-50">
                                                    <td className="py-2.5 pr-4 font-medium text-slate-900">
                                                        {lead.slug ? (
                                                            <Link
                                                                to={`/institution/${lead.slug}`}
                                                                className="text-purple-700 hover:underline"
                                                            >
                                                                {lead.school_name}
                                                            </Link>
                                                        ) : (
                                                            lead.school_name
                                                        )}
                                                    </td>
                                                    <td className="py-2.5 pr-4">
                                                        <span className="px-2 py-0.5 rounded bg-purple-50 text-purple-700 text-xs font-semibold">
                                                            {lead.board || '—'}
                                                        </span>
                                                    </td>
                                                    <td className="py-2.5 pr-4 text-slate-600">
                                                        {[lead.city, lead.state].filter(Boolean).join(', ') || '—'}
                                                    </td>
                                                    <td className="py-2.5 pr-4 text-slate-600">{lead.email}</td>
                                                    <td className="py-2.5 pr-4 text-right font-semibold text-purple-700">
                                                        {lead.click_count}
                                                    </td>
                                                    <td className="py-2.5 text-right text-xs text-slate-500">
                                                        {lead.last_clicked_at
                                                            ? new Date(lead.last_clicked_at).toLocaleString()
                                                            : '—'}
                                                    </td>
                                                </tr>
                                            ))}
                                        </tbody>
                                    </table>
                                </div>
                            ) : (
                                <p className="text-sm text-slate-500">
                                    No uncompleted claim clicks yet — schools that open their claim link without finishing will appear here automatically.
                                </p>
                            )}
                        </div>

                        {/* A/B Template Performance (HTML Card vs Plain Text) */}
                        {data?.by_variant?.length > 0 && (
                            <div className="card p-6">
                                <h2 className="text-base font-semibold text-slate-900 mb-3">
                                    A/B Test Performance: HTML Card vs. Plain Text (Primary Inbox)
                                </h2>
                                <table className="min-w-full text-sm">
                                    <thead>
                                        <tr className="border-b border-slate-200 text-left text-xs font-semibold text-slate-500 uppercase">
                                            <th className="py-2">Variant</th>
                                            <th className="py-2 text-right">Sent</th>
                                            <th className="py-2 text-right">Clicks (CTR)</th>
                                            <th className="py-2 text-right">Claimed</th>
                                            <th className="py-2 text-right">Bounce</th>
                                        </tr>
                                    </thead>
                                    <tbody className="divide-y divide-slate-100">
                                        {data.by_variant.map((row) => (
                                            <tr key={row.key}>
                                                <td className="py-2 font-semibold text-slate-800">
                                                    {row.key === 'plain' ? 'Plain Text (Primary)' : row.key === 'html' ? 'HTML Card' : row.key}
                                                </td>
                                                <td className="py-2 text-right">{row.sent}</td>
                                                <td className="py-2 text-right text-purple-700 font-semibold">
                                                    {row.clicked} ({row.ctr_pct}%)
                                                </td>
                                                <td className="py-2 text-right text-emerald-700 font-semibold">
                                                    {row.claimed} ({row.claim_pct}%)
                                                </td>
                                                <td className="py-2 text-right text-slate-600">{row.bounce_pct}%</td>
                                            </tr>
                                        ))}
                                    </tbody>
                                </table>
                            </div>
                        )}

                        {/* Breakdowns: By Board & By Email Domain Type */}
                        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
                            <div className="card p-6">
                                <h2 className="text-base font-semibold text-slate-900 mb-3">Performance by Board</h2>
                                {data?.by_board?.length > 0 ? (
                                    <table className="min-w-full text-sm">
                                        <thead>
                                            <tr className="border-b border-slate-200 text-left text-xs font-semibold text-slate-500 uppercase">
                                                <th className="py-2">Board</th>
                                                <th className="py-2 text-right">Sent</th>
                                                <th className="py-2 text-right">Clicks (CTR)</th>
                                                <th className="py-2 text-right">Claimed</th>
                                                <th className="py-2 text-right">Bounce</th>
                                            </tr>
                                        </thead>
                                        <tbody className="divide-y divide-slate-100">
                                            {data.by_board.map((row) => (
                                                <tr key={row.key}>
                                                    <td className="py-2 font-semibold text-slate-800">{row.key}</td>
                                                    <td className="py-2 text-right">{row.sent}</td>
                                                    <td className="py-2 text-right text-purple-700">
                                                        {row.clicked} ({row.ctr_pct}%)
                                                    </td>
                                                    <td className="py-2 text-right text-emerald-700 font-semibold">
                                                        {row.claimed} ({row.claim_pct}%)
                                                    </td>
                                                    <td className="py-2 text-right text-slate-600">{row.bounce_pct}%</td>
                                                </tr>
                                            ))}
                                        </tbody>
                                    </table>
                                ) : (
                                    <p className="text-sm text-slate-500">No board sends recorded yet.</p>
                                )}
                            </div>

                            <div className="card p-6">
                                <h2 className="text-base font-semibold text-slate-900 mb-3">
                                    Custom School Domain vs. Free Webmail
                                </h2>
                                {data?.by_domain_type?.length > 0 ? (
                                    <table className="min-w-full text-sm">
                                        <thead>
                                            <tr className="border-b border-slate-200 text-left text-xs font-semibold text-slate-500 uppercase">
                                                <th className="py-2">Domain Type</th>
                                                <th className="py-2 text-right">Sent</th>
                                                <th className="py-2 text-right">Clicks (CTR)</th>
                                                <th className="py-2 text-right">Claimed</th>
                                                <th className="py-2 text-right">Bounce</th>
                                            </tr>
                                        </thead>
                                        <tbody className="divide-y divide-slate-100">
                                            {data.by_domain_type.map((row) => (
                                                <tr key={row.key}>
                                                    <td className="py-2 font-medium text-slate-800">
                                                        {row.key === 'custom_domain'
                                                            ? 'Custom School Domain'
                                                            : row.key === 'free_webmail'
                                                            ? 'Free Webmail (Gmail/Yahoo)'
                                                            : row.key}
                                                    </td>
                                                    <td className="py-2 text-right">{row.sent}</td>
                                                    <td className="py-2 text-right text-purple-700">
                                                        {row.clicked} ({row.ctr_pct}%)
                                                    </td>
                                                    <td className="py-2 text-right text-emerald-700 font-semibold">
                                                        {row.claimed} ({row.claim_pct}%)
                                                    </td>
                                                    <td className="py-2 text-right text-slate-600">{row.bounce_pct}%</td>
                                                </tr>
                                            ))}
                                        </tbody>
                                    </table>
                                ) : (
                                    <p className="text-sm text-slate-500">No domain metrics recorded yet.</p>
                                )}
                            </div>
                        </div>

                        {/* Daily 14-Day Send & Claim Trend */}
                        {data?.daily_trend?.length > 0 && (
                            <div className="card p-6">
                                <h2 className="text-base font-semibold text-slate-900 mb-4">
                                    Daily Outreach Trend (Last 14 Days)
                                </h2>
                                <div className="flex items-end gap-2 h-36">
                                    {data.daily_trend.map((day) => {
                                        const maxSent = Math.max(...data.daily_trend.map((d) => d.sent), 1);
                                        const hPct = Math.max((day.sent / maxSent) * 100, 6);
                                        return (
                                            <div key={day.date} className="flex-1 flex flex-col items-center gap-1">
                                                <span className="text-[11px] font-semibold text-slate-600">
                                                    {day.sent}
                                                    {day.claimed > 0 ? ` / ${day.claimed}✓` : ''}
                                                </span>
                                                <div
                                                    className="w-full bg-indigo-500 rounded-t transition-all"
                                                    style={{ height: `${hPct}%` }}
                                                    title={`${day.date}: Sent ${day.sent}, Clicked ${day.clicked}, Claimed ${day.claimed}, Bounced ${day.bounced}`}
                                                />
                                                <span className="text-[10px] text-slate-400">
                                                    {day.date.slice(5)}
                                                </span>
                                            </div>
                                        );
                                    })}
                                </div>
                            </div>
                        )}

                        {/* Live Activity Feed */}
                        <div className="card p-6">
                            <h2 className="text-base font-semibold text-slate-900 mb-4">Recent Activity Feed</h2>
                            {data?.recent_events?.length > 0 ? (
                                <div className="divide-y divide-slate-100">
                                    {data.recent_events.map((ev) => (
                                        <div
                                            key={ev.id}
                                            className="py-2.5 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 text-sm"
                                        >
                                            <div className="flex items-center gap-2.5 flex-wrap">
                                                <span
                                                    className={`px-2 py-0.5 rounded text-[11px] font-bold ${
                                                        EVENT_BADGE[ev.event_type] || 'bg-slate-100 text-slate-700'
                                                    }`}
                                                >
                                                    {ev.event_type}
                                                </span>
                                                <span className="font-medium text-slate-800">
                                                    {ev.school_name || ev.recipient_email}
                                                </span>
                                                {ev.school_name && (
                                                    <span className="text-xs text-slate-500">({ev.recipient_email})</span>
                                                )}
                                                {ev.campaign === 'test' && (
                                                    <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-100 text-slate-500">
                                                        test
                                                    </span>
                                                )}
                                            </div>
                                            <span className="text-xs text-slate-400 whitespace-nowrap">
                                                {new Date(ev.created_at).toLocaleString()}
                                            </span>
                                        </div>
                                    ))}
                                </div>
                            ) : (
                                <p className="text-sm text-slate-500">
                                    No activity logged yet. Any click, claim, unsubscribe, or bounce will show up here in real time.
                                </p>
                            )}
                        </div>
                    </>
                )}
            </div>
        </DashboardLayout>
    );
}
