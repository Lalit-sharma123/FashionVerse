import { useEffect, useState } from 'react';
import { Award, Calendar, Check, Flame, MapPin, MessageSquare, Plus, Trophy, Users, X } from 'lucide-react';
import { authFetch, optionalAuthFetch } from '../lib/firebase.ts';
import type {
  Community,
  FashionBattle,
  FashionChallenge,
  UserProfile,
} from '../types/fashionverse.ts';
import { MediaImage } from './MediaImage.tsx';

interface CommunityBattlesViewProps {
  currentUser: UserProfile | null;
  onRequireSignIn: () => void;
  onSelectUsername?: (username: string) => void;
}

interface LeaderboardEntry {
  id: number;
  username: string;
  displayName: string;
  avatarUrl: string;
  role: string;
  points: number;
  streakDays: number;
}

export function CommunityBattlesView({
  currentUser,
  onRequireSignIn,
  onSelectUsername,
}: CommunityBattlesViewProps) {
  const [communities, setCommunities] = useState<Community[]>([]);
  const [discussions, setDiscussions] = useState<
    Array<{
      id: number;
      communityId: number;
      title: string;
      content: string;
      postType: string;
      votesA: number;
      votesB: number;
      myVote: string | null;
      authorName: string;
      authorUsername: string;
    }>
  >([]);
  const [battles, setBattles] = useState<FashionBattle[]>([]);
  const [challenges, setChallenges] = useState<FashionChallenge[]>([]);
  const [leaderboard, setLeaderboard] = useState<LeaderboardEntry[]>([]);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');

  // Create community form
  const [showCreateComm, setShowCreateComm] = useState(false);
  const [commName, setCommName] = useState('');
  const [commDesc, setCommDesc] = useState('');
  const [commCategory, setCommCategory] = useState('Minimalist');
  const [commRules, setCommRules] = useState('Be respectful, constructive, and credit original creators.');
  const [commPrivate, setCommPrivate] = useState(false);

  // Create discussion
  const [selectedCommunityId, setSelectedCommunityId] = useState<number>(0);
  const [discTitle, setDiscTitle] = useState('');
  const [discContent, setDiscContent] = useState('');
  const [discType, setDiscType] = useState<'discussion' | 'rate_my_outfit' | 'poll'>('discussion');

  // Host community event
  const [hostEventCommId, setHostEventCommId] = useState<number | null>(null);
  const [evTitle, setEvTitle] = useState('');
  const [evDesc, setEvDesc] = useState('');
  const [evDate, setEvDate] = useState('');
  const [evLocation, setEvLocation] = useState('');

  // Launch Challenge & Battle (Verified Creator / Mod / Admin)
  const [showLaunchChallenge, setShowLaunchChallenge] = useState(false);
  const [chTitle, setChTitle] = useState('');
  const [chDesc, setChDesc] = useState('');
  const [chCat, setChCat] = useState('Sustainable');
  const [chFreq, setChFreq] = useState<'daily' | 'weekly' | 'monthly'>('weekly');
  const [chPoints, setChPoints] = useState('150');

  const [showLaunchBattle, setShowLaunchBattle] = useState(false);
  const [batTitle, setBatTitle] = useState('');
  const [batTheme, setBatTheme] = useState('');

  const canLaunchPrograms = Boolean(
    currentUser &&
      (currentUser.role === 'admin' ||
        currentUser.role === 'moderator' ||
        (currentUser.role === 'creator' && currentUser.isVerified)),
  );

  const loadData = async () => {
    const [cRes, bRes, chRes] = await Promise.all([
      optionalAuthFetch('/api/v1/communities'),
      optionalAuthFetch('/api/v1/battles'),
      optionalAuthFetch('/api/v1/challenges'),
    ]);
    const [cData, bData, chData] = await Promise.all([cRes.json(), bRes.json(), chRes.json()]);
    const list = cData.communities || [];
    setCommunities(list);
    setDiscussions(cData.discussions || []);
    setBattles(bData.battles || []);
    setChallenges(chData.challenges || []);
    setLeaderboard(chData.leaderboard || []);
    if (list[0] && !selectedCommunityId) setSelectedCommunityId(list[0].id);
  };

  useEffect(() => {
    void loadData();
  }, [currentUser?.id]);

  const handleJoin = async (communityId: number) => {
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    setError('');
    const res = await authFetch(`/api/v1/communities/${communityId}/join`, { method: 'POST' });
    const data = await res.json();
    if (res.ok) {
      if (data.pending) {
        setCommunities((prev) =>
          prev.map((c) => (c.id === communityId ? { ...c, hasPendingRequest: true } : c)),
        );
        setNotice('Join request sent to community moderators.');
        return;
      }
      setCommunities((prev) =>
        prev.map((c) =>
          c.id === communityId
            ? {
                ...c,
                isMember: data.joined,
                hasPendingRequest: false,
                membersCount: Math.max(0, c.membersCount + (data.joined ? 1 : -1)),
              }
            : c,
        ),
      );
    }
  };

  const handleDecideRequest = async (
    communityId: number,
    reqId: number,
    decision: 'approved' | 'rejected',
  ) => {
    setError('');
    const res = await authFetch(`/api/v1/communities/${communityId}/requests/${reqId}/decide`, {
      method: 'POST',
      body: JSON.stringify({ decision }),
    });
    const data = await res.json();
    if (!res.ok) return setError(data.error || 'Could not process join request.');
    setNotice(`Join request ${decision}.`);
    await loadData();
  };

  const handleHostEvent = async (e: React.FormEvent, communityId: number) => {
    e.preventDefault();
    if (!currentUser) return onRequireSignIn();
    setError('');
    const res = await authFetch(`/api/v1/communities/${communityId}/events`, {
      method: 'POST',
      body: JSON.stringify({
        title: evTitle,
        description: evDesc,
        eventDate: evDate,
        location: evLocation || 'Online Showcase',
      }),
    });
    const data = await res.json();
    if (!res.ok) return setError(data.error || 'Could not host event.');
    setHostEventCommId(null);
    setEvTitle('');
    setEvDesc('');
    setEvDate('');
    setEvLocation('');
    setNotice(`Event "${data.event.title}" published.`);
    await loadData();
  };

  const handleRsvpEvent = async (eventId: number) => {
    if (!currentUser) return onRequireSignIn();
    const res = await authFetch(`/api/v1/community-events/${eventId}/rsvp`, { method: 'POST' });
    const data = await res.json();
    if (res.ok) {
      setCommunities((prev) =>
        prev.map((c) => ({
          ...c,
          events: (c.events || []).map((ev) =>
            ev.id === eventId ? { ...ev, myRsvped: data.rsvped, rsvpCount: data.rsvpCount } : ev,
          ),
        })),
      );
    }
  };

  const handleLaunchChallenge = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!currentUser) return onRequireSignIn();
    setError('');
    const res = await authFetch('/api/v1/challenges', {
      method: 'POST',
      body: JSON.stringify({
        title: chTitle,
        description: chDesc,
        category: chCat,
        frequency: chFreq,
        rewardPoints: Number(chPoints || 150),
      }),
    });
    const data = await res.json();
    if (!res.ok) return setError(data.error || 'Could not launch challenge.');
    setChTitle('');
    setChDesc('');
    setShowLaunchChallenge(false);
    setNotice(`Launched challenge "${data.challenge.title}".`);
    await loadData();
  };

  const handleLaunchBattle = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!currentUser) return onRequireSignIn();
    setError('');
    const res = await authFetch('/api/v1/battles', {
      method: 'POST',
      body: JSON.stringify({ title: batTitle, theme: batTheme }),
    });
    const data = await res.json();
    if (!res.ok) return setError(data.error || 'Could not launch battle.');
    setBatTitle('');
    setBatTheme('');
    setShowLaunchBattle(false);
    setNotice(`Style battle "${data.battle.title}" is now live for voting.`);
    await loadData();
  };

  const handleJoinChallenge = async (challengeId: number) => {
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    setError('');
    const res = await authFetch(`/api/v1/challenges/${challengeId}/join`, {
      method: 'POST',
      body: JSON.stringify({ entryNote: 'Entered weekly editorial style challenge' }),
    });
    const data = await res.json();
    if (!res.ok) {
      setError(data.error || 'Could not join challenge.');
      return;
    }
    setNotice(`Challenge joined! Earned +${data.pointsAwarded || 25} style points.`);
    await loadData();
  };

  const handleCreateCommunity = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    setError('');
    const res = await authFetch('/api/v1/communities', {
      method: 'POST',
      body: JSON.stringify({
        name: commName,
        description: commDesc,
        category: commCategory,
        rules: commRules,
        isPrivate: commPrivate,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      setError(data.error || 'Could not create community.');
      return;
    }
    setCommName('');
    setCommDesc('');
    setShowCreateComm(false);
    setNotice(`Community "${data.community.name}" created.`);
    await loadData();
    if (data.community?.id) setSelectedCommunityId(data.community.id);
  };

  const handlePostDiscussion = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    if (!selectedCommunityId || !discTitle.trim() || !discContent.trim()) return;
    const res = await authFetch(`/api/v1/communities/${selectedCommunityId}/posts`, {
      method: 'POST',
      body: JSON.stringify({ title: discTitle, content: discContent, postType: discType }),
    });
    const data = await res.json();
    if (res.ok && data.discussion) {
      setDiscussions((prev) => [data.discussion, ...prev]);
      setDiscTitle('');
      setDiscContent('');
    }
  };

  const handleVoteThread = async (postId: number, choice: 'A' | 'B') => {
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    setError('');
    const res = await authFetch(`/api/v1/community-posts/${postId}/vote`, {
      method: 'POST',
      body: JSON.stringify({ choice }),
    });
    const data = await res.json();
    if (!res.ok) {
      setError(data.error || 'Could not record thread vote.');
      return;
    }
    setDiscussions((prev) =>
      prev.map((d) =>
        d.id === postId
          ? {
              ...d,
              votesA: data.discussion.votesA,
              votesB: data.discussion.votesB,
              myVote: data.myVote,
            }
          : d,
      ),
    );
  };

  const handleVote = async (battleId: number, choice: 'A' | 'B') => {
    if (!currentUser) {
      onRequireSignIn();
      return;
    }
    setError('');
    const res = await authFetch(`/api/v1/battles/${battleId}/vote`, {
      method: 'POST',
      body: JSON.stringify({ choice }),
    });
    const data = await res.json();
    if (!res.ok) {
      setError(data.error || 'Could not record vote.');
      return;
    }
    setBattles((prev) =>
      prev.map((b) =>
        b.id === battleId
          ? {
              ...b,
              votesA: data.battle.votesA,
              votesB: data.battle.votesB,
              myVote: data.myVote,
            }
          : b,
      ),
    );
  };

  return (
    <div className="space-y-10">
      {notice && (
        <div className="p-3 text-xs border border-emerald-300 dark:border-emerald-900 bg-emerald-50 dark:bg-emerald-950/30 text-emerald-800 dark:text-emerald-300 rounded-md">
          {notice}
        </div>
      )}
      {error && (
        <div className="p-3 text-xs border border-red-300 dark:border-red-900 bg-red-50 dark:bg-red-950/30 text-red-700 dark:text-red-300 rounded-md">
          {error}
        </div>
      )}

      {/* Fashion Challenges & Leaderboard */}
      <section className="grid grid-cols-1 lg:grid-cols-12 gap-8">
        <div className="lg:col-span-7 space-y-4">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div>
              <p className="text-xs uppercase tracking-widest text-[#6E6963] dark:text-zinc-400">
                Daily &amp; Weekly Style Prompts
              </p>
              <h3 className="font-editorial text-2xl sm:text-3xl font-semibold mt-0.5">
                Fashion Challenges
              </h3>
            </div>
            {canLaunchPrograms && (
              <button
                type="button"
                onClick={() => setShowLaunchChallenge((v) => !v)}
                className="inline-flex items-center gap-1 px-3 py-1.5 text-xs font-medium bg-violet-700 text-white rounded-md"
              >
                <Plus className="w-3.5 h-3.5" />
                {showLaunchChallenge ? 'Close' : 'Launch Challenge'}
              </button>
            )}
          </div>

          {showLaunchChallenge && canLaunchPrograms && (
            <form
              onSubmit={handleLaunchChallenge}
              className="p-4 bg-white dark:bg-[#141418] border border-violet-300 dark:border-violet-800 rounded-lg space-y-3 text-xs"
            >
              <input
                type="text"
                required
                value={chTitle}
                onChange={(e) => setChTitle(e.target.value)}
                placeholder="Challenge Title (e.g. Zero-Waste Linen Edit)"
                className="w-full px-3 py-2 rounded border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
              <textarea
                rows={2}
                required
                value={chDesc}
                onChange={(e) => setChDesc(e.target.value)}
                placeholder="Challenge prompt and styling criteria..."
                className="w-full px-3 py-2 rounded border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
              <div className="grid grid-cols-3 gap-2">
                <input
                  type="text"
                  value={chCat}
                  onChange={(e) => setChCat(e.target.value)}
                  placeholder="Category"
                  className="px-2.5 py-1.5 rounded border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
                <select
                  value={chFreq}
                  onChange={(e) => setChFreq(e.target.value as 'daily' | 'weekly' | 'monthly')}
                  className="px-2.5 py-1.5 rounded border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
                >
                  <option value="daily">Daily</option>
                  <option value="weekly">Weekly</option>
                  <option value="monthly">Monthly</option>
                </select>
                <input
                  type="number"
                  min={25}
                  value={chPoints}
                  onChange={(e) => setChPoints(e.target.value)}
                  placeholder="Reward pts"
                  className="px-2.5 py-1.5 rounded border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
                />
              </div>
              <button type="submit" className="px-4 py-1.5 bg-violet-700 text-white font-medium rounded">
                Publish Challenge
              </button>
            </form>
          )}
          <div className="space-y-4">
            {challenges.map((ch) => (
              <div
                key={ch.id}
                className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-2.5"
              >
                <div className="flex items-center justify-between text-xs text-[#6E6963] dark:text-zinc-400">
                  <span className="capitalize">
                    {ch.frequency} · {ch.category}
                  </span>
                  <span className="font-mono tabular-nums text-violet-700 dark:text-violet-400 font-semibold">
                    +{ch.rewardPoints} pts · {ch.participantsCount} entries
                  </span>
                </div>
                <h4 className="font-editorial text-xl font-semibold">{ch.title}</h4>
                <p className="text-xs text-[#57524C] dark:text-zinc-300">{ch.description}</p>
                <div className="flex items-center justify-between pt-1">
                  <span className="text-[11px] text-[#6E6963] dark:text-zinc-400">
                    Closes {new Date(ch.endsAt).toLocaleDateString('en-IN')}
                  </span>
                  <button
                    type="button"
                    disabled={ch.hasJoined}
                    onClick={() => handleJoinChallenge(ch.id)}
                    className={`px-3.5 py-1.5 text-xs font-medium rounded-md ${
                      ch.hasJoined
                        ? 'bg-[#EFEAE2] dark:bg-zinc-900 text-[#6E6963] cursor-not-allowed'
                        : 'bg-violet-700 text-white hover:bg-violet-800'
                    }`}
                  >
                    {ch.hasJoined ? 'Challenge Joined' : 'Join Challenge (+25 pts)'}
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>

        <div className="lg:col-span-5 space-y-4">
          <div>
            <p className="text-xs uppercase tracking-widest text-[#6E6963] dark:text-zinc-400">
              Community Recognition
            </p>
            <h3 className="font-editorial text-2xl sm:text-3xl font-semibold mt-0.5 flex items-center gap-2">
              <Trophy className="w-5 h-5 text-violet-700 dark:text-violet-400" />
              Style Leaderboard
            </h3>
          </div>
          <div className="p-4 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-2.5">
            {leaderboard.map((entry, idx) => (
              <div
                key={entry.id}
                className="flex items-center justify-between gap-3 py-2 border-b border-[#EFEAE2] dark:border-zinc-800 last:border-none last:pb-0 text-xs"
              >
                <div className="flex items-center gap-2.5 min-w-0">
                  <span className="font-mono w-5 text-[#6E6963]">#{idx + 1}</span>
                  <div className="w-8 h-8 rounded-full overflow-hidden bg-[#EFEAE2] dark:bg-zinc-800 shrink-0">
                    <MediaImage
                      src={entry.avatarUrl}
                      alt={entry.displayName}
                      className="w-full h-full object-cover"
                      fallbackLabel={entry.displayName[0]}
                    />
                  </div>
                  <div className="min-w-0">
                    <button
                      type="button"
                      onClick={() => onSelectUsername?.(entry.username)}
                      className="font-semibold hover:text-violet-700 dark:hover:text-violet-400 truncate block text-left"
                    >
                      {entry.displayName}
                    </button>
                    <p className="text-[11px] text-[#6E6963] dark:text-zinc-400 truncate">
                      @{entry.username} · {entry.role}
                    </p>
                  </div>
                </div>
                <div className="text-right shrink-0 font-mono tabular-nums">
                  <p className="font-semibold">{entry.points.toLocaleString('en-IN')} pts</p>
                  <p className="text-[11px] text-[#6E6963] inline-flex items-center gap-1">
                    <Flame className="w-3 h-3 text-amber-500" />
                    {entry.streakDays}d streak
                  </p>
                </div>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Fashion Battles */}
      <section className="space-y-5">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <p className="text-xs uppercase tracking-widest text-[#6E6963] dark:text-zinc-400">
              Weekly Runway Face-Off
            </p>
            <h3 className="font-editorial text-2xl sm:text-3xl font-semibold mt-0.5">
              Outfit vs. Outfit Battles
            </h3>
          </div>
          {canLaunchPrograms && (
            <button
              type="button"
              onClick={() => setShowLaunchBattle((v) => !v)}
              className="inline-flex items-center gap-1 px-3 py-1.5 text-xs font-medium bg-violet-700 text-white rounded-md"
            >
              <Plus className="w-3.5 h-3.5" />
              {showLaunchBattle ? 'Close' : 'Launch Style Battle'}
            </button>
          )}
        </div>

        {showLaunchBattle && canLaunchPrograms && (
          <form
            onSubmit={handleLaunchBattle}
            className="p-4 bg-white dark:bg-[#141418] border border-violet-300 dark:border-violet-800 rounded-lg grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs"
          >
            <input
              type="text"
              required
              value={batTitle}
              onChange={(e) => setBatTitle(e.target.value)}
              placeholder="Battle Title (e.g. Velvet vs. Handloom Silk)"
              className="px-3 py-2 rounded border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
            />
            <input
              type="text"
              required
              value={batTheme}
              onChange={(e) => setBatTheme(e.target.value)}
              placeholder="Theme (e.g. Festive Reception Tailoring)"
              className="px-3 py-2 rounded border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
            />
            <button type="submit" className="px-4 py-2 bg-violet-700 text-white font-medium rounded">
              Start Battle
            </button>
          </form>
        )}

        <div className="space-y-6">
          {battles.map((battle) => {
            const total = Math.max(1, battle.votesA + battle.votesB);
            const pctA = Math.round((battle.votesA / total) * 100);
            const pctB = 100 - pctA;

            return (
              <div
                key={battle.id}
                className="p-6 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-5"
              >
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                  <div>
                    <p className="text-xs text-[#6E6963] dark:text-zinc-400">{battle.theme}</p>
                    <h4 className="font-editorial text-2xl font-semibold">{battle.title}</h4>
                  </div>
                  <span className="inline-flex items-center gap-1.5 text-xs font-mono tabular-nums text-[#6E6963] dark:text-zinc-400">
                    <Award className="w-4 h-4 text-violet-700 dark:text-violet-400" />
                    {battle.votesA + battle.votesB} verified votes
                  </span>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                  {[
                    { side: 'A' as const, contender: battle.contenderA, votes: battle.votesA, pct: pctA },
                    { side: 'B' as const, contender: battle.contenderB, votes: battle.votesB, pct: pctB },
                  ].map((item) => (
                    <div
                      key={item.side}
                      className="border border-[#E7E2DA] dark:border-zinc-800 rounded-lg overflow-hidden flex flex-col"
                    >
                      <div className="aspect-[4/3] bg-[#EFEAE2] dark:bg-zinc-900">
                        <MediaImage
                          src={item.contender?.imageUrl}
                          alt={item.contender?.title || `Look ${item.side}`}
                          className="w-full h-full object-cover object-top"
                        />
                      </div>
                      <div className="p-4 space-y-3">
                        <div>
                          <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                            Contender {item.side} ·{' '}
                            {item.contender?.authorUsername ? (
                              <button
                                type="button"
                                onClick={() => onSelectUsername?.(item.contender!.authorUsername)}
                                className="hover:text-violet-700 dark:hover:text-violet-400 underline"
                              >
                                {item.contender.authorDisplayName}
                              </button>
                            ) : (
                              item.contender?.authorDisplayName
                            )}
                          </p>
                          <h5 className="font-semibold text-sm">{item.contender?.title}</h5>
                        </div>

                        <div className="space-y-1.5">
                          <div className="h-1.5 w-full bg-[#EFEAE2] dark:bg-zinc-800 rounded-full overflow-hidden">
                            <div
                              className="h-full bg-violet-700 transition-all"
                              style={{ width: `${item.pct}%` }}
                            />
                          </div>
                          <div className="flex items-center justify-between text-xs font-mono tabular-nums">
                            <span>{item.pct}%</span>
                            <span>{item.votes} votes</span>
                          </div>
                        </div>

                        <button
                          type="button"
                          disabled={Boolean(battle.myVote)}
                          onClick={() => handleVote(battle.id, item.side)}
                          className={`w-full py-2 text-xs font-medium rounded-md transition-colors ${
                            battle.myVote === item.side
                              ? 'bg-violet-700 text-white'
                              : battle.myVote
                                ? 'bg-[#EFEAE2] dark:bg-zinc-900 text-[#6E6963] cursor-not-allowed'
                                : 'border border-violet-700 text-violet-700 dark:text-violet-400 hover:bg-violet-50 dark:hover:bg-violet-950/30'
                          }`}
                        >
                          {battle.myVote === item.side
                            ? `Voted Contender ${item.side}`
                            : battle.myVote
                              ? 'Vote Recorded'
                              : `Vote Look ${item.side}`}
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
      </section>

      {/* Communities & Discussions */}
      <section className="grid grid-cols-1 lg:grid-cols-12 gap-8">
        <div className="lg:col-span-5 space-y-4">
          <div className="flex items-center justify-between gap-2">
            <h3 className="font-editorial text-2xl font-semibold">Fashion Communities</h3>
            <button
              type="button"
              onClick={() => setShowCreateComm((v) => !v)}
              className="inline-flex items-center gap-1 px-3 py-1.5 text-xs font-medium bg-violet-700 text-white rounded-md"
            >
              <Plus className="w-3.5 h-3.5" />
              {showCreateComm ? 'Close' : 'Create Community'}
            </button>
          </div>

          {showCreateComm && (
            <form
              onSubmit={handleCreateCommunity}
              className="p-4 bg-white dark:bg-[#141418] border border-violet-300 dark:border-violet-800 rounded-lg space-y-3"
            >
              <h4 className="font-editorial text-lg font-semibold">Launch a Style Community</h4>
              <input
                type="text"
                required
                value={commName}
                onChange={(e) => setCommName(e.target.value)}
                placeholder="Community Name (e.g. Jaipur Slow Textile Club)"
                className="w-full px-3 py-2 text-xs rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
              <textarea
                rows={2}
                required
                value={commDesc}
                onChange={(e) => setCommDesc(e.target.value)}
                placeholder="Focus, aesthetic, and what members share..."
                className="w-full px-3 py-2 text-xs rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
              <div className="grid grid-cols-2 gap-2 text-xs">
                <select
                  value={commCategory}
                  onChange={(e) => setCommCategory(e.target.value)}
                  className="px-2.5 py-1.5 rounded border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
                >
                  <option value="Minimalist">Minimalist</option>
                  <option value="Streetwear">Streetwear</option>
                  <option value="Sustainable">Sustainable</option>
                  <option value="Ethnic">Ethnic</option>
                  <option value="Luxury">Luxury</option>
                </select>
                <label className="inline-flex items-center gap-1.5 px-2">
                  <input
                    type="checkbox"
                    checked={commPrivate}
                    onChange={(e) => setCommPrivate(e.target.checked)}
                  />
                  <span>Private Group</span>
                </label>
              </div>
              <input
                type="text"
                value={commRules}
                onChange={(e) => setCommRules(e.target.value)}
                placeholder="Community Rules..."
                className="w-full px-3 py-2 text-xs rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
              />
              <button
                type="submit"
                className="w-full py-2 text-xs font-medium bg-violet-700 text-white rounded-md"
              >
                Publish Community
              </button>
            </form>
          )}

          <div className="space-y-3">
            {communities.map((c) => (
              <div
                key={c.id}
                className="p-4 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-2"
              >
                <div className="flex items-center justify-between text-xs text-[#6E6963] dark:text-zinc-400">
                  <span>
                    {c.category}
                    {c.isPrivate ? ' · Private' : ''}
                  </span>
                  <span className="inline-flex items-center gap-1 tabular-nums">
                    <Users className="w-3.5 h-3.5" />
                    {c.membersCount.toLocaleString('en-IN')}
                  </span>
                </div>
                <h4 className="font-semibold text-sm">{c.name}</h4>
                <p className="text-xs text-[#57524C] dark:text-zinc-400">{c.description}</p>
                {c.rules && (
                  <p className="text-[11px] text-[#6E6963] dark:text-zinc-400 bg-[#FAF8F5] dark:bg-zinc-900/70 px-2.5 py-1.5 rounded">
                    Rules: {c.rules}
                  </p>
                )}
                <div className="flex flex-wrap items-center gap-2 pt-1">
                  <button
                    type="button"
                    disabled={Boolean(c.hasPendingRequest && !c.isMember)}
                    onClick={() => handleJoin(c.id)}
                    className={`px-3 py-1.5 text-xs font-medium rounded-md border ${
                      c.isMember
                        ? 'border-[#D7D0C5] dark:border-zinc-700'
                        : c.hasPendingRequest
                          ? 'border-amber-400 text-amber-700 dark:text-amber-300 cursor-not-allowed'
                          : 'border-violet-700 bg-violet-700 text-white'
                    }`}
                  >
                    {c.isMember
                      ? 'Joined'
                      : c.hasPendingRequest
                        ? 'Request Pending'
                        : c.isPrivate
                          ? 'Request Access'
                          : 'Join Community'}
                  </button>
                  {currentUser && (c.isMember || c.creatorId === currentUser.id || currentUser.role === 'admin') && (
                    <button
                      type="button"
                      onClick={() => setHostEventCommId(hostEventCommId === c.id ? null : c.id)}
                      className="inline-flex items-center gap-1 px-2.5 py-1.5 text-xs border border-[#D7D0C5] dark:border-zinc-700 rounded-md hover:bg-[#FAF8F5] dark:hover:bg-zinc-900"
                    >
                      <Calendar className="w-3.5 h-3.5" />
                      Host Event
                    </button>
                  )}
                </div>

                {hostEventCommId === c.id && (
                  <form
                    onSubmit={(e) => handleHostEvent(e, c.id)}
                    className="p-3 rounded border border-violet-200 dark:border-violet-800 bg-[#FAF8F5] dark:bg-zinc-900 space-y-2 text-xs"
                  >
                    <input
                      type="text"
                      required
                      value={evTitle}
                      onChange={(e) => setEvTitle(e.target.value)}
                      placeholder="Event Title (e.g. Weekend Capsule Swap)"
                      className="w-full px-2.5 py-1.5 rounded border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-[#141418]"
                    />
                    <input
                      type="text"
                      required
                      value={evDesc}
                      onChange={(e) => setEvDesc(e.target.value)}
                      placeholder="Short agenda or meetup notes..."
                      className="w-full px-2.5 py-1.5 rounded border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-[#141418]"
                    />
                    <div className="grid grid-cols-2 gap-2">
                      <input
                        type="text"
                        required
                        value={evDate}
                        onChange={(e) => setEvDate(e.target.value)}
                        placeholder="Date (e.g. Sun, 5 PM IST)"
                        className="px-2.5 py-1.5 rounded border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-[#141418]"
                      />
                      <input
                        type="text"
                        value={evLocation}
                        onChange={(e) => setEvLocation(e.target.value)}
                        placeholder="City or Live Stream"
                        className="px-2.5 py-1.5 rounded border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-[#141418]"
                      />
                    </div>
                    <button type="submit" className="px-3 py-1 bg-violet-700 text-white rounded font-medium">
                      Publish Event
                    </button>
                  </form>
                )}

                {/* Community Events & RSVPs */}
                {c.events && c.events.length > 0 && (
                  <div className="pt-2 border-t border-[#EFEAE2] dark:border-zinc-800 space-y-2">
                    <p className="text-[11px] font-semibold uppercase tracking-wider text-[#6E6963] dark:text-zinc-400">
                      Upcoming Events
                    </p>
                    {c.events.map((ev) => (
                      <div
                        key={ev.id}
                        className="p-2.5 rounded bg-[#FAF8F5] dark:bg-zinc-900 border border-[#EFEAE2] dark:border-zinc-800 flex items-center justify-between gap-2 text-xs"
                      >
                        <div className="min-w-0">
                          <p className="font-semibold truncate">{ev.title}</p>
                          <p className="text-[11px] text-[#6E6963] dark:text-zinc-400 inline-flex items-center gap-1 flex-wrap">
                            <span>{ev.eventDate}</span>
                            <span>·</span>
                            <MapPin className="w-3 h-3 inline" />
                            <span>{ev.location}</span>
                          </p>
                        </div>
                        <button
                          type="button"
                          onClick={() => handleRsvpEvent(ev.id)}
                          className={`px-2.5 py-1 rounded text-[11px] font-medium shrink-0 ${
                            ev.myRsvped
                              ? 'bg-emerald-700 text-white'
                              : 'border border-violet-700 text-violet-700 dark:text-violet-400'
                          }`}
                        >
                          {ev.myRsvped ? `Going (${ev.rsvpCount})` : `RSVP (${ev.rsvpCount})`}
                        </button>
                      </div>
                    ))}
                  </div>
                )}

                {/* Moderator Pending Join Requests */}
                {c.pendingRequests && c.pendingRequests.length > 0 && (
                  <div className="pt-2 border-t border-[#EFEAE2] dark:border-zinc-800 space-y-2">
                    <p className="text-[11px] font-semibold text-amber-700 dark:text-amber-400">
                      Pending Join Requests ({c.pendingRequests.length})
                    </p>
                    {c.pendingRequests.map((req) => (
                      <div
                        key={req.id}
                        className="p-2 rounded border border-[#E7E2DA] dark:border-zinc-700 flex items-center justify-between gap-2 text-xs"
                      >
                        <span className="truncate">
                          {req.displayName || 'Member'} (@{req.username})
                        </span>
                        <div className="flex items-center gap-1 shrink-0">
                          <button
                            type="button"
                            onClick={() => handleDecideRequest(c.id, req.id, 'approved')}
                            className="p-1 bg-emerald-700 text-white rounded"
                            aria-label="Approve request"
                          >
                            <Check className="w-3.5 h-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => handleDecideRequest(c.id, req.id, 'rejected')}
                            className="p-1 border border-[#D7D0C5] dark:border-zinc-700 rounded"
                            aria-label="Reject request"
                          >
                            <X className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>

        <div className="lg:col-span-7 space-y-5">
          <form
            onSubmit={handlePostDiscussion}
            className="p-5 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-3"
          >
            <h4 className="font-editorial text-xl font-semibold">Start a Community Thread</h4>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <select
                value={selectedCommunityId}
                onChange={(e) => setSelectedCommunityId(Number(e.target.value))}
                className="px-3 py-2 text-xs rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
              >
                {communities.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
              <select
                value={discType}
                onChange={(e) =>
                  setDiscType(e.target.value as 'discussion' | 'rate_my_outfit' | 'poll')
                }
                className="px-3 py-2 text-xs rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-white dark:bg-zinc-900"
              >
                <option value="discussion">Styling Discussion</option>
                <option value="rate_my_outfit">Rate My Outfit</option>
                <option value="poll">Color / Silhouette Poll</option>
              </select>
            </div>
            <input
              type="text"
              required
              value={discTitle}
              onChange={(e) => setDiscTitle(e.target.value)}
              placeholder="Thread headline..."
              className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
            />
            <textarea
              rows={2}
              required
              value={discContent}
              onChange={(e) => setDiscContent(e.target.value)}
              placeholder="Ask for tailoring feedback, fabric sourcing tips, or color combinations..."
              className="w-full px-3 py-2 text-sm rounded-md border border-[#D7D0C5] dark:border-zinc-700 bg-transparent"
            />
            <button
              type="submit"
              className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-medium bg-violet-700 text-white rounded-md"
            >
              <MessageSquare className="w-3.5 h-3.5" />
              Post Thread
            </button>
          </form>

          <div className="space-y-3">
            {discussions.map((d) => {
              const isVotable = d.postType === 'poll' || d.postType === 'rate_my_outfit';
              return (
                <div
                  key={d.id}
                  className="p-4 bg-white dark:bg-[#141418] border border-[#E7E2DA] dark:border-zinc-800 rounded-lg space-y-2"
                >
                  <p className="text-xs text-[#6E6963] dark:text-zinc-400">
                    {d.postType.replaceAll('_', ' ')} ·{' '}
                    <button
                      type="button"
                      onClick={() => onSelectUsername?.(d.authorUsername)}
                      className="hover:text-violet-700 dark:hover:text-violet-400 underline"
                    >
                      {d.authorName} (@{d.authorUsername})
                    </button>
                  </p>
                  <h5 className="font-semibold text-sm">{d.title}</h5>
                  <p className="text-xs text-[#57524C] dark:text-zinc-300">{d.content}</p>
                  {isVotable && (
                    <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-[#EFEAE2] dark:border-zinc-800 text-xs">
                      <button
                        type="button"
                        disabled={Boolean(d.myVote)}
                        onClick={() => handleVoteThread(d.id, 'A')}
                        className={`px-3 py-1 rounded border ${
                          d.myVote === 'A'
                            ? 'border-violet-700 bg-violet-700 text-white'
                            : 'border-[#D7D0C5] dark:border-zinc-700 hover:bg-[#FAF8F5] dark:hover:bg-zinc-900'
                        }`}
                      >
                        {d.postType === 'rate_my_outfit' ? 'Standout Look' : 'Option A'} ({d.votesA || 0})
                      </button>
                      <button
                        type="button"
                        disabled={Boolean(d.myVote)}
                        onClick={() => handleVoteThread(d.id, 'B')}
                        className={`px-3 py-1 rounded border ${
                          d.myVote === 'B'
                            ? 'border-violet-700 bg-violet-700 text-white'
                            : 'border-[#D7D0C5] dark:border-zinc-700 hover:bg-[#FAF8F5] dark:hover:bg-zinc-900'
                        }`}
                      >
                        {d.postType === 'rate_my_outfit' ? 'Refine Styling' : 'Option B'} ({d.votesB || 0})
                      </button>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      </section>
    </div>
  );
}
