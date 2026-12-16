/**
 * Public School Claim Page
 * Mounted at /claim/:token
 *
 * Lets a school administrator verify & take control of their AcadWorld directory
 * page in one step using the signed link sent to their official email.
 */
import { useState, useEffect } from 'react';
import { useParams, Link } from 'react-router-dom';
import { outreachAPI } from '../../services/api';
import {
    CheckCircleIcon,
    XCircleIcon,
    ArrowPathIcon,
    BuildingLibraryIcon,
    ShieldCheckIcon,
    MapPinIcon,
    GlobeAltIcon,
} from '@heroicons/react/24/outline';

export default function ClaimSchoolPage() {
    const { token } = useParams();
    const [status, setStatus] = useState('loading'); // 'loading' | 'ready' | 'claimed' | 'error'
    const [errorMessage, setErrorMessage] = useState('');
    const [claimInfo, setClaimInfo] = useState(null);

    const [fullName, setFullName] = useState('');
    const [designation, setDesignation] = useState('');
    const [password, setPassword] = useState('');
    const [confirmPassword, setConfirmPassword] = useState('');
    const [submitting, setSubmitting] = useState(false);
    const [formError, setFormError] = useState('');
    const [claimedSlug, setClaimedSlug] = useState('');

    // Zero-friction assisted activation / delegation mode (no password needed)
    const [mode, setMode] = useState('self'); // 'self' | 'assist'
    const [coordName, setCoordName] = useState('');
    const [coordEmail, setCoordEmail] = useState('');
    const [coordPhone, setCoordPhone] = useState('');
    const [assistSubmitting, setAssistSubmitting] = useState(false);
    const [assistMessage, setAssistMessage] = useState('');

    useEffect(() => {
        if (token) {
            loadClaimInfo();
        }
    }, [token]);

    const loadClaimInfo = async () => {
        setStatus('loading');
        setErrorMessage('');
        try {
            const res = await outreachAPI.getClaimInfo(token);
            setClaimInfo(res.data);
            if (res.data.poc_name) {
                setFullName(res.data.poc_name);
            }
            setStatus('ready');
        } catch (err) {
            setErrorMessage(
                err.response?.data?.error || 'This claim link is invalid or has expired.'
            );
            setStatus('error');
        }
    };

    const handleSubmit = async (e) => {
        e.preventDefault();
        setFormError('');

        if (!password || password.length < 8) {
            setFormError('Password must be at least 8 characters long.');
            return;
        }
        if (!claimInfo?.account_exists && password !== confirmPassword) {
            setFormError('Passwords do not match.');
            return;
        }

        setSubmitting(true);
        try {
            const res = await outreachAPI.submitClaim(token, {
                password,
                full_name: fullName.trim(),
                designation: designation.trim(),
            });

            if (res.data.access) {
                localStorage.setItem('accessToken', res.data.access);
            }
            if (res.data.refresh) {
                localStorage.setItem('refreshToken', res.data.refresh);
            }

            setClaimedSlug(res.data.institution_slug || claimInfo?.institution?.slug || '');
            setStatus('claimed');
        } catch (err) {
            setFormError(
                err.response?.data?.error || 'Could not complete claim. Please check your details and try again.'
            );
        } finally {
            setSubmitting(false);
        }
    };

    const handleAssistSubmit = async (e) => {
        e.preventDefault();
        setFormError('');
        setAssistSubmitting(true);
        try {
            const res = await outreachAPI.requestAssist(token, {
                coordinator_name: coordName.trim(),
                coordinator_email: coordEmail.trim(),
                coordinator_phone: coordPhone.trim(),
            });
            setAssistMessage(
                res.data.message || 'Received! The AcadWorld Team will activate your school page shortly.'
            );
            setStatus('assist_done');
        } catch (err) {
            setFormError(err.response?.data?.error || 'Could not submit request. Please try again.');
        } finally {
            setAssistSubmitting(false);
        }
    };

    const inst = claimInfo?.institution;
    const locationText = [inst?.city, inst?.state].filter(Boolean).join(', ');
    const completionPct = Math.max(35, Math.min(95, inst?.profile_completion_percentage || 55));

    return (
        <div className="min-h-screen bg-gradient-to-br from-slate-100 via-indigo-50/40 to-purple-50/40 py-10 px-4 flex items-center justify-center">
            <div className="w-full max-w-lg">
                {/* Brand Header */}
                <div className="text-center mb-6">
                    <Link to="/" className="inline-flex items-center gap-2.5">
                        <div className="w-11 h-11 rounded-xl bg-gradient-to-br from-purple-600 to-indigo-600 flex items-center justify-center shadow-md">
                            <span className="text-lg font-extrabold text-white">AW</span>
                        </div>
                        <span className="text-2xl font-bold text-slate-900 tracking-tight">AcadWorld</span>
                    </Link>
                    <p className="text-xs font-semibold uppercase tracking-wider text-purple-700 mt-2">
                        Official School Verification Portal
                    </p>
                </div>

                <div className="bg-white rounded-2xl shadow-lg border border-slate-200/80 overflow-hidden">
                    {status === 'loading' && (
                        <div className="p-10 text-center">
                            <div className="inline-flex items-center justify-center w-14 h-14 bg-purple-50 rounded-full mb-4">
                                <ArrowPathIcon className="w-7 h-7 text-purple-600 animate-spin" />
                            </div>
                            <h2 className="text-lg font-bold text-slate-900 mb-1">Loading your school profile…</h2>
                            <p className="text-sm text-slate-500">Verifying your secure claim token.</p>
                        </div>
                    )}

                    {status === 'error' && (
                        <div className="p-10 text-center">
                            <div className="inline-flex items-center justify-center w-14 h-14 bg-red-50 rounded-full mb-4">
                                <XCircleIcon className="w-8 h-8 text-red-500" />
                            </div>
                            <h2 className="text-xl font-bold text-slate-900 mb-2">Claim Link Unavailable</h2>
                            <p className="text-sm text-slate-600 mb-6">{errorMessage}</p>
                            <div className="flex flex-col gap-2.5">
                                <Link
                                    to="/support"
                                    className="w-full inline-flex items-center justify-center rounded-xl bg-gradient-to-r from-purple-600 to-indigo-600 text-white font-semibold py-3 text-sm hover:opacity-95 transition"
                                >
                                    Contact Support for a Fresh Link
                                </Link>
                                <Link
                                    to="/login"
                                    className="text-xs font-medium text-slate-500 hover:text-purple-700 py-1"
                                >
                                    Already have an account? Sign in
                                </Link>
                            </div>
                        </div>
                    )}

                    {status === 'claimed' && (
                        <div className="p-10 text-center">
                            <div className="inline-flex items-center justify-center w-16 h-16 bg-emerald-50 rounded-full mb-4">
                                <CheckCircleIcon className="w-10 h-10 text-emerald-500" />
                            </div>
                            <h2 className="text-2xl font-bold text-slate-900 mb-2">Page Verified &amp; Claimed!</h2>
                            <p className="text-sm text-slate-600 mb-6">
                                You now have official admin control over <strong>{inst?.name}</strong> on AcadWorld.
                            </p>
                            <div className="flex flex-col gap-3">
                                <button
                                    type="button"
                                    onClick={() => { window.location.href = '/institution/dashboard'; }}
                                    className="w-full rounded-xl bg-gradient-to-r from-purple-600 to-indigo-600 text-white font-semibold py-3.5 text-sm shadow-md hover:opacity-95 transition cursor-pointer"
                                >
                                    Open School Admin Dashboard →
                                </button>
                                {claimedSlug && (
                                    <button
                                        type="button"
                                        onClick={() => { window.location.href = `/institution/${claimedSlug}`; }}
                                        className="w-full rounded-xl bg-slate-100 text-slate-700 font-semibold py-3 text-sm hover:bg-slate-200 transition cursor-pointer"
                                    >
                                        View Your Live School Page
                                    </button>
                                )}
                            </div>
                        </div>
                    )}

                    {status === 'assist_done' && (
                        <div className="p-10 text-center">
                            <div className="inline-flex items-center justify-center w-16 h-16 bg-emerald-50 rounded-full mb-4">
                                <CheckCircleIcon className="w-10 h-10 text-emerald-500" />
                            </div>
                            <h2 className="text-2xl font-bold text-slate-900 mb-2">Activation Request Received!</h2>
                            <p className="text-sm text-slate-600 mb-6">{assistMessage}</p>
                            <Link
                                to="/"
                                className="inline-flex items-center justify-center w-full rounded-xl bg-gradient-to-r from-purple-600 to-indigo-600 text-white font-semibold py-3 text-sm hover:opacity-95 transition"
                            >
                                Explore AcadWorld →
                            </Link>
                        </div>
                    )}

                    {status === 'ready' && inst && (
                        <>
                            {/* School Preview Banner */}
                            <div className="bg-gradient-to-r from-slate-900 via-indigo-900 to-purple-800 px-6 py-5 text-white">
                                <div className="flex items-start justify-between gap-3">
                                    <div className="flex items-start gap-3">
                                        <div className="w-11 h-11 rounded-xl bg-white/15 border border-white/25 flex items-center justify-center flex-shrink-0">
                                            <BuildingLibraryIcon className="w-6 h-6 text-purple-200" />
                                        </div>
                                        <div>
                                            <h1 className="text-lg font-bold leading-snug">{inst.name}</h1>
                                            {locationText && (
                                                <p className="text-xs text-indigo-200 flex items-center gap-1 mt-1">
                                                    <MapPinIcon className="w-3.5 h-3.5 flex-shrink-0" />
                                                    {locationText}
                                                    {inst.establishment_year ? ` · Est. ${inst.establishment_year}` : ''}
                                                </p>
                                            )}
                                        </div>
                                    </div>
                                    {inst.board_label && (
                                        <span className="px-2.5 py-1 rounded-full bg-white/15 border border-white/25 text-[11px] font-semibold whitespace-nowrap">
                                            {inst.board_label}
                                        </span>
                                    )}
                                </div>

                                <div className="mt-4">
                                    <div className="flex justify-between text-[11px] text-indigo-200 mb-1">
                                        <span>Directory Profile Readiness</span>
                                        <span className="font-semibold text-white">{completionPct}%</span>
                                    </div>
                                    <div className="w-full h-1.5 bg-white/20 rounded-full overflow-hidden">
                                        <div
                                            className="h-full bg-gradient-to-r from-purple-300 to-emerald-300 rounded-full"
                                            style={{ width: `${completionPct}%` }}
                                        />
                                    </div>
                                </div>
                            </div>

                            {/* Mode Switcher: Instant Self-Claim vs Zero-Friction Assisted Setup */}
                            <div className="px-6 pt-5 pb-0">
                                <div className="grid grid-cols-2 gap-1.5 p-1 bg-slate-100 rounded-xl text-xs font-semibold">
                                    <button
                                        type="button"
                                        onClick={() => { setMode('self'); setFormError(''); }}
                                        className={`py-2 rounded-lg transition cursor-pointer ${
                                            mode === 'self'
                                                ? 'bg-white text-purple-700 shadow-sm'
                                                : 'text-slate-600 hover:text-slate-900'
                                        }`}
                                    >
                                        Activate Now (30s)
                                    </button>
                                    <button
                                        type="button"
                                        onClick={() => { setMode('assist'); setFormError(''); }}
                                        className={`py-2 rounded-lg transition cursor-pointer ${
                                            mode === 'assist'
                                                ? 'bg-white text-purple-700 shadow-sm'
                                                : 'text-slate-600 hover:text-slate-900'
                                        }`}
                                    >
                                        Delegate / Assisted Setup
                                    </button>
                                </div>
                            </div>

                            {mode === 'assist' ? (
                                <form onSubmit={handleAssistSubmit} className="p-6 sm:p-7 space-y-4">
                                    <div className="rounded-xl bg-purple-50 border border-purple-200 px-3.5 py-3 text-xs text-purple-900 leading-relaxed">
                                        <strong>No password needed right now.</strong> Click below and our team will activate <strong>{inst.name}</strong> for you — or share a colleague's details if someone else should manage the page.
                                    </div>

                                    <div>
                                        <label className="block text-xs font-semibold text-slate-700 mb-1">
                                            Coordinator Name <span className="font-normal text-slate-400">(optional)</span>
                                        </label>
                                        <input
                                            type="text"
                                            value={coordName}
                                            onChange={(e) => setCoordName(e.target.value)}
                                            placeholder="e.g., Admissions / Communications Head"
                                            className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-purple-500"
                                        />
                                    </div>

                                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                                        <div>
                                            <label className="block text-xs font-semibold text-slate-700 mb-1">
                                                Coordinator Email <span className="font-normal text-slate-400">(optional)</span>
                                            </label>
                                            <input
                                                type="email"
                                                value={coordEmail}
                                                onChange={(e) => setCoordEmail(e.target.value)}
                                                placeholder="Leave blank to use this email"
                                                className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-purple-500"
                                            />
                                        </div>
                                        <div>
                                            <label className="block text-xs font-semibold text-slate-700 mb-1">
                                                Phone / WhatsApp <span className="font-normal text-slate-400">(optional)</span>
                                            </label>
                                            <input
                                                type="text"
                                                value={coordPhone}
                                                onChange={(e) => setCoordPhone(e.target.value)}
                                                placeholder="Optional quick callback number"
                                                className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-purple-500"
                                            />
                                        </div>
                                    </div>

                                    {formError && (
                                        <div className="rounded-xl bg-red-50 border border-red-200 px-3.5 py-2.5 text-xs text-red-700">
                                            {formError}
                                        </div>
                                    )}

                                    <button
                                        type="submit"
                                        disabled={assistSubmitting}
                                        className="w-full rounded-xl bg-gradient-to-r from-purple-600 to-indigo-600 text-white font-semibold py-3.5 text-sm shadow-md hover:opacity-95 transition disabled:opacity-50 cursor-pointer"
                                    >
                                        {assistSubmitting ? 'Sending Request…' : 'Request Free Assisted Activation →'}
                                    </button>
                                </form>
                            ) : (
                            /* Claim Form */
                            <form onSubmit={handleSubmit} className="p-6 sm:p-7 space-y-4">
                                <div className="flex items-center gap-2.5 rounded-xl bg-emerald-50 border border-emerald-200 px-3.5 py-2.5 text-xs text-emerald-800">
                                    <ShieldCheckIcon className="w-5 h-5 text-emerald-600 flex-shrink-0" />
                                    <div>
                                        Pre-verified via official email: <strong className="break-all">{claimInfo.email}</strong>
                                    </div>
                                </div>

                                {inst.website && (
                                    <div className="flex items-center gap-2 text-xs text-slate-500">
                                        <GlobeAltIcon className="w-4 h-4 text-slate-400" />
                                        <span className="truncate">{inst.website}</span>
                                    </div>
                                )}

                                {claimInfo.already_claimed && claimInfo.claimed_by_this_email && (
                                    <div className="rounded-xl bg-blue-50 border border-blue-200 p-3 text-xs text-blue-800">
                                        This school page is already linked to your account. Enter your password below to sign in, or{' '}
                                        <Link to="/login" className="underline font-semibold">go to Sign In</Link>.
                                    </div>
                                )}

                                {!claimInfo.account_exists && (
                                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                                        <div>
                                            <label className="block text-xs font-semibold text-slate-700 mb-1">
                                                Admin / Coordinator Name
                                            </label>
                                            <input
                                                type="text"
                                                value={fullName}
                                                onChange={(e) => setFullName(e.target.value)}
                                                placeholder="e.g., Principal or HR Lead"
                                                className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-purple-500"
                                            />
                                        </div>
                                        <div>
                                            <label className="block text-xs font-semibold text-slate-700 mb-1">
                                                Role / Designation
                                            </label>
                                            <input
                                                type="text"
                                                value={designation}
                                                onChange={(e) => setDesignation(e.target.value)}
                                                placeholder="e.g., Principal, HR Manager"
                                                className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-purple-500"
                                            />
                                        </div>
                                    </div>
                                )}

                                <div>
                                    <label className="block text-xs font-semibold text-slate-700 mb-1">
                                        {claimInfo.account_exists ? 'Your AcadWorld Password' : 'Create Admin Password'}
                                    </label>
                                    <input
                                        type="password"
                                        required
                                        minLength={8}
                                        value={password}
                                        onChange={(e) => setPassword(e.target.value)}
                                        placeholder="Minimum 8 characters"
                                        className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-purple-500"
                                    />
                                </div>

                                {!claimInfo.account_exists && (
                                    <div>
                                        <label className="block text-xs font-semibold text-slate-700 mb-1">
                                            Confirm Password
                                        </label>
                                        <input
                                            type="password"
                                            required
                                            minLength={8}
                                            value={confirmPassword}
                                            onChange={(e) => setConfirmPassword(e.target.value)}
                                            placeholder="Re-enter password"
                                            className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-purple-500"
                                        />
                                    </div>
                                )}

                                {formError && (
                                    <div className="rounded-xl bg-red-50 border border-red-200 px-3.5 py-2.5 text-xs text-red-700">
                                        {formError}
                                    </div>
                                )}

                                <button
                                    type="submit"
                                    disabled={submitting}
                                    className="w-full rounded-xl bg-gradient-to-r from-purple-600 to-indigo-600 text-white font-semibold py-3.5 text-sm shadow-md hover:opacity-95 transition disabled:opacity-50 cursor-pointer"
                                >
                                    {submitting ? 'Activating Admin Access…' : 'Claim & Verify School Page →'}
                                </button>

                                <p className="text-[11px] text-center text-slate-400 leading-relaxed">
                                    Free forever for verified schools. Personal contact details of Principals and Heads of School are never displayed publicly.
                                </p>
                            </form>
                            )}
                        </>
                    )}
                </div>
            </div>
        </div>
    );
}
