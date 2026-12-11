/**
 * Public 1-Click Unsubscribe Page
 * Mounted at /unsubscribe
 * Supports ?token=<signed_token> or manual email input.
 */
import { useState, useEffect } from 'react';
import { useSearchParams, Link } from 'react-router-dom';
import { outreachAPI } from '../../services/api';
import {
    CheckCircleIcon,
    EnvelopeIcon,
    ArrowPathIcon,
} from '@heroicons/react/24/outline';

export default function UnsubscribePage() {
    const [searchParams] = useSearchParams();
    const token = searchParams.get('token') || '';
    const emailParam = searchParams.get('email') || '';

    const [email, setEmail] = useState(emailParam);
    const [status, setStatus] = useState(token ? 'loading' : 'ready'); // 'loading' | 'ready' | 'done'
    const [message, setMessage] = useState('');
    const [error, setError] = useState('');
    const [submitting, setSubmitting] = useState(false);

    useEffect(() => {
        if (token) {
            loadTokenInfo();
        }
    }, [token]);

    const loadTokenInfo = async () => {
        setStatus('loading');
        setError('');
        try {
            const res = await outreachAPI.getUnsubscribeInfo({ token });
            setEmail(res.data.email || '');
            if (res.data.already_unsubscribed) {
                setMessage(`${res.data.email} is already unsubscribed from AcadWorld outreach emails.`);
                setStatus('done');
            } else {
                setStatus('ready');
            }
        } catch (err) {
            setError(err.response?.data?.error || 'Could not validate link. Enter your email below to unsubscribe.');
            setStatus('ready');
        }
    };

    const handleUnsubscribe = async (e) => {
        e.preventDefault();
        setError('');
        setSubmitting(true);
        try {
            const payload = token ? { token } : { email: email.trim() };
            const res = await outreachAPI.submitUnsubscribe(payload);
            setMessage(res.data.message || 'You have been unsubscribed.');
            setStatus('done');
        } catch (err) {
            setError(err.response?.data?.error || 'Please enter a valid email address.');
        } finally {
            setSubmitting(false);
        }
    };

    return (
        <div className="min-h-screen flex items-center justify-center bg-gradient-to-br from-slate-100 to-slate-200 py-12 px-4">
            <div className="w-full max-w-md">
                <div className="text-center mb-7">
                    <div className="inline-flex items-center justify-center w-14 h-14 bg-gradient-to-br from-purple-600 to-indigo-600 rounded-2xl mb-3 shadow-md">
                        <span className="text-xl font-bold text-white">AW</span>
                    </div>
                    <h1 className="text-2xl font-bold text-slate-900">AcadWorld</h1>
                </div>

                <div className="bg-white rounded-2xl shadow-sm border border-slate-200 p-8 text-center">
                    {status === 'loading' && (
                        <>
                            <div className="inline-flex items-center justify-center w-14 h-14 bg-purple-50 rounded-full mb-4">
                                <ArrowPathIcon className="w-7 h-7 text-purple-600 animate-spin" />
                            </div>
                            <h2 className="text-lg font-bold text-slate-900 mb-1">Loading preferences…</h2>
                        </>
                    )}

                    {status === 'done' && (
                        <>
                            <div className="inline-flex items-center justify-center w-14 h-14 bg-emerald-50 rounded-full mb-4">
                                <CheckCircleIcon className="w-9 h-9 text-emerald-500" />
                            </div>
                            <h2 className="text-xl font-bold text-slate-900 mb-2">Unsubscribed</h2>
                            <p className="text-sm text-slate-600 mb-6">{message}</p>
                            <Link
                                to="/"
                                className="inline-flex items-center justify-center w-full rounded-xl bg-slate-900 text-white font-semibold py-3 text-sm hover:bg-slate-800 transition"
                            >
                                Return to AcadWorld
                            </Link>
                        </>
                    )}

                    {status === 'ready' && (
                        <form onSubmit={handleUnsubscribe} className="space-y-4 text-left">
                            <div className="text-center">
                                <div className="inline-flex items-center justify-center w-14 h-14 bg-slate-100 rounded-full mb-3">
                                    <EnvelopeIcon className="w-7 h-7 text-slate-600" />
                                </div>
                                <h2 className="text-xl font-bold text-slate-900 mb-1">Unsubscribe from Outreach</h2>
                                <p className="text-xs text-slate-500">
                                    Confirm below to stop receiving school directory outreach emails from AcadWorld.
                                </p>
                            </div>

                            <div>
                                <label className="block text-xs font-semibold text-slate-700 mb-1">
                                    Email Address
                                </label>
                                <input
                                    type="email"
                                    required
                                    value={email}
                                    readOnly={Boolean(token && email && !error)}
                                    onChange={(e) => setEmail(e.target.value)}
                                    placeholder="school@example.com"
                                    className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm bg-slate-50 focus:bg-white focus:outline-none focus:ring-2 focus:ring-purple-500"
                                />
                            </div>

                            {error && (
                                <div className="rounded-xl bg-red-50 border border-red-200 px-3 py-2 text-xs text-red-700">
                                    {error}
                                </div>
                            )}

                            <button
                                type="submit"
                                disabled={submitting}
                                className="w-full rounded-xl bg-slate-900 text-white font-semibold py-3 text-sm hover:bg-slate-800 transition disabled:opacity-50 cursor-pointer"
                            >
                                {submitting ? 'Processing…' : 'Confirm Unsubscribe'}
                            </button>

                            <p className="text-[11px] text-center text-slate-400">
                                Need your school listing updated or removed?{' '}
                                <Link to="/support" className="underline hover:text-slate-600">Contact Support</Link>
                            </p>
                        </form>
                    )}
                </div>
            </div>
        </div>
    );
}
