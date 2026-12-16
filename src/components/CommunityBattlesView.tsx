import { useEffect, useState } from 'react';
import { Award, Flame, MessageSquare, Plus, Trophy, Users } from 'lucide-react';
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
    const res = await authFetch(`/api/v1/communities/${communityId}/join`, { method: 'POST' });
    const data = await res.json();
    if (res.ok) {
      setCommunities((prev) =>
        prev.map((c) =>
          c.id === communityId
            ? {
                ...c,
                isMember: data.joined,
                membersCount: c.membersCount + (data.joined ? 1 : -1),
              }
            : c,
        ),
      );
    }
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
          <div>
            <p className="text-xs uppercase tracking-widest text-[#6E6963] dark:text-zinc-400">
              Daily &amp; Weekly Style Prompts
            </p>
            <h3 className="font-editorial text-2xl sm:text-3xl font-semibold mt-0.5">
              Fashion Challenges
            </h3>
          </div>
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
        <div>
          <p className="text-xs uppercase tracking-widest text-[#6E6963] dark:text-zinc-400">
            Weekly Runway Face-Off
          </p>
          <h3 className="font-editorial text-2xl sm:text-3xl font-semibold mt-0.5">
            Outfit vs. Outfit Battles
          </h3>
        </div>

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
                <button
                  type="button"
                  onClick={() => handleJoin(c.id)}
                  className={`px-3 py-1.5 text-xs font-medium rounded-md border ${
                    c.isMember
                      ? 'border-[#D7D0C5] dark:border-zinc-700'
                      : 'border-violet-700 bg-violet-700 text-white'
                  }`}
                >
                  {c.isMember ? 'Joined' : 'Join Community'}
                </button>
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
