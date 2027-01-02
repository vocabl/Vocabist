"""FastAPI router for Vocabist Social Learning, Communities & Collaborative Vocabulary (`/api/social/*`)."""
from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query

import personal_vocab as pv
import social_store as ss

log = logging.getLogger("vocabist.social.api")


def build_social_router(
    *,
    get_current_user: Callable,
    get_social_repo: Callable,
    get_pv_repo: Callable,
    is_admin_user: Callable,
    get_rate_limit_repo: Optional[Callable] = None,
) -> APIRouter:
    async def _is_admin(user: dict) -> bool:
        """is_admin_user may be sync (tests) or async (server: roles from both layers)."""
        import inspect
        r = is_admin_user(user)
        if inspect.isawaitable(r):
            r = await r
        return bool(r)

    router = APIRouter(prefix="/social", tags=["social-communities"])
    _limiter = ss.SocialRateLimiter()

    def _check_rate(bucket: str, uid: str, limit: int = 30, window_seconds: int = 60) -> None:
        if not _limiter.allow(bucket, uid, limit=limit, window_seconds=window_seconds):
            raise HTTPException(
                status_code=429,
                detail=f"Rate limit exceeded for {bucket}. Please wait.",
                headers={"Retry-After": str(max(1, int(window_seconds)))},
            )

    async def _rl(policy_name: str, uid: str, fallback_limit: int = 30, window_seconds: int = 60) -> None:
        """Apply shared PostgreSQL rate_limit_hit (Migration 031) when configured, else bounded local LRU."""
        if get_rate_limit_repo is not None:
            import rate_limit
            rl_repo = get_rate_limit_repo()
            if rl_repo is not None and policy_name in rate_limit.POLICIES:
                await rate_limit.consume(rl_repo, policy_name, uid)
                return
        _check_rate(policy_name, uid, limit=fallback_limit, window_seconds=window_seconds)

    def _srepo() -> ss.BaseSocialRepository:
        try:
            return get_social_repo()
        except ss.SocialPersistenceError as exc:
            raise HTTPException(status_code=503, detail=str(exc))

    def _handle_err(exc: Exception):
        if isinstance(exc, (ss.SocialPersistenceError, pv.PersonalVocabPersistenceError)):
            raise HTTPException(status_code=503, detail=str(exc))
        raise exc

    async def _require_community_role(srepo: ss.BaseSocialRepository, cid: str, uid: str, min_role: str) -> Dict[str, Any]:
        mem = await srepo.get_member(cid, uid)
        if not mem or mem.get("status") != "active":
            raise HTTPException(status_code=403, detail="Active community membership required.")
        if ss.ROLE_RANK.get(mem.get("role", "member"), 0) < ss.ROLE_RANK.get(min_role, 99):
            raise HTTPException(status_code=403, detail=f"Requires {min_role} role or higher.")
        return mem

    # ------------------------------------------------------------------
    # 1. Social Profiles & Privacy
    # ------------------------------------------------------------------
    @router.put("/profile")
    async def social_upsert_profile(body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        srepo = _srepo()
        try:
            existing = await srepo.get_profile(uid)
            raw_username = body.get("username") or (existing or {}).get("username") or f"learner_{uid[-6:]}"
            username = ss.valid_username(raw_username)
            if not username:
                raise HTTPException(status_code=422, detail="Username must be 3-32 lowercase letters, digits, or underscores.")
            owner = await srepo.find_profile_by_username(username)
            if owner and owner["user_id"] != uid:
                raise HTTPException(status_code=409, detail="Username is already taken.")
            display_name = ss.clean_text(body.get("display_name") or (existing or {}).get("display_name") or user.get("name") or username, 80)
            if not display_name:
                raise HTTPException(status_code=422, detail="display_name is required.")
            vis = str(body.get("profile_visibility") or (existing or {}).get("profile_visibility") or "public")
            if vis not in ss.ALLOWED_PROFILE_VIS:
                raise HTTPException(status_code=422, detail="Invalid profile_visibility.")
            req_pol = str(body.get("allow_requests") or (existing or {}).get("allow_requests") or "everyone")
            if req_pol not in ss.ALLOWED_REQUEST_POLICY:
                req_pol = "everyone"
            msg_pol = str(body.get("allow_messages") or (existing or {}).get("allow_messages") or "connections")
            if msg_pol not in ss.ALLOWED_MSG_POLICY:
                msg_pol = "connections"
            lvl = body.get("learning_level", (existing or {}).get("learning_level"))
            if lvl not in ss.ALLOWED_LEVELS:
                lvl = None
            row = {
                "user_id": uid,
                "username": username,
                "display_name": display_name,
                "bio": ss.clean_text(body.get("bio", (existing or {}).get("bio", "")), 400),
                "avatar_url": ss.clean_text(body.get("avatar_url", (existing or {}).get("avatar_url") or ""), 300) or None,
                "interests": ss.clean_str_list(body.get("interests", (existing or {}).get("interests", []))),
                "languages": ss.clean_str_list(body.get("languages", (existing or {}).get("languages", []))),
                "exam_interests": ss.clean_str_list(body.get("exam_interests", (existing or {}).get("exam_interests", []))),
                "learning_level": lvl,
                "is_mentor": bool(body.get("is_mentor", (existing or {}).get("is_mentor", False))),
                "mentor_bio": ss.clean_text(body.get("mentor_bio", (existing or {}).get("mentor_bio", "")), 400),
                "profile_visibility": vis,
                "show_activity": bool(body.get("show_activity", (existing or {}).get("show_activity", True))),
                "show_achievements": bool(body.get("show_achievements", (existing or {}).get("show_achievements", True))),
                "show_collections": bool(body.get("show_collections", (existing or {}).get("show_collections", True))),
                "show_stats": bool(body.get("show_stats", (existing or {}).get("show_stats", True))),
                "show_in_rankings": bool(body.get("show_in_rankings", (existing or {}).get("show_in_rankings", True))),
                "allow_requests": req_pol,
                "allow_messages": msg_pol,
            }
            saved = await srepo.upsert_profile(row)
            return {"profile": ss.sanitize_public_profile(saved, viewer_id=uid)}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    @router.get("/profiles/me")
    async def social_my_profile(user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        srepo = _srepo()
        try:
            prof = await srepo.get_profile(uid)
            if not prof:
                return {"profile": None}
            followers = await srepo.list_followers(uid)
            following = await srepo.list_following(uid)
            comms = await srepo.list_user_communities(uid)
            achs = await srepo.list_achievements(uid)
            return {
                "profile": ss.sanitize_public_profile(
                    prof,
                    viewer_id=uid,
                    stats={"followers": len(followers), "following": len(following), "communities": len(comms)},
                    achievements=achs,
                    communities=[{"id": c["id"], "slug": c["slug"], "name": c["name"], "role": c.get("member_role")} for c in comms],
                )
            }
        except Exception as exc:
            _handle_err(exc)

    @router.get("/profiles/{target_id_or_username}")
    async def social_get_profile(target_id_or_username: str, user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        srepo = _srepo()
        try:
            prof = await srepo.get_profile(target_id_or_username) or await srepo.find_profile_by_username(target_id_or_username)
            if not prof:
                raise HTTPException(status_code=404, detail="Profile not found.")
            tid = prof["user_id"]
            if tid != uid and await srepo.is_blocked_either_way(uid, tid):
                raise HTTPException(status_code=404, detail="Profile not found.")
            is_flw = await srepo.is_following(uid, tid)
            con = await srepo.get_connection_between(uid, tid)
            is_con = bool(con and con.get("status") == "accepted")
            followers = await srepo.list_followers(tid)
            following = await srepo.list_following(tid)
            comms = await srepo.list_user_communities(tid)
            achs = await srepo.list_achievements(tid)
            return {
                "profile": ss.sanitize_public_profile(
                    prof,
                    viewer_id=uid,
                    is_follower=is_flw,
                    is_connection=is_con,
                    stats={"followers": len(followers), "following": len(following), "communities": len(comms)},
                    achievements=achs,
                    communities=[{"id": c["id"], "slug": c["slug"], "name": c["name"]} for c in comms if c.get("visibility") == "public"],
                ),
                "viewer_is_following": is_flw,
                "connection_status": con.get("status") if con else None,
            }
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    # ------------------------------------------------------------------
    # 2. Follows, Connections, Blocks & Mutes
    # ------------------------------------------------------------------
    @router.post("/follow/{target_id}")
    async def social_follow(target_id: str, user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        if target_id == uid:
            raise HTTPException(status_code=422, detail="Cannot follow yourself.")
        srepo = _srepo()
        try:
            if await srepo.is_blocked_either_way(uid, target_id):
                raise HTTPException(status_code=403, detail="Cannot follow this learner.")
            await srepo.follow(uid, target_id)
            await srepo.create_notification({
                "id": ss.new_id("ntf"), "recipient_id": target_id, "actor_id": uid,
                "category": "new_follower", "title": "New follower", "body": "Someone started following your learning journey.",
                "entity_type": "profile", "entity_id": uid,
            })
            return {"following": True, "target_id": target_id}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    @router.delete("/follow/{target_id}")
    async def social_unfollow(target_id: str, user: dict = Depends(get_current_user)):
        srepo = _srepo()
        try:
            await srepo.unfollow(user["user_id"], target_id)
            return {"following": False, "target_id": target_id}
        except Exception as exc:
            _handle_err(exc)

    @router.post("/connections/request/{target_id}")
    async def social_request_connection(target_id: str, user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        if target_id == uid:
            raise HTTPException(status_code=422, detail="Cannot connect with yourself.")
        srepo = _srepo()
        try:
            if await srepo.is_blocked_either_way(uid, target_id):
                raise HTTPException(status_code=403, detail="Cannot send connection request to this learner.")
            tprof = await srepo.get_profile(target_id)
            if tprof and tprof.get("allow_requests") == "none":
                raise HTTPException(status_code=403, detail="This learner is not accepting connection requests.")
            if tprof and tprof.get("allow_requests") == "followers" and not await srepo.is_following(target_id, uid):
                raise HTTPException(status_code=403, detail="This learner only accepts requests from people they follow.")
            con = await srepo.create_connection_request(uid, target_id)
            await srepo.create_notification({
                "id": ss.new_id("ntf"), "recipient_id": target_id, "actor_id": uid,
                "category": "connection_request", "title": "Connection request", "body": "You received a new connection request.",
                "entity_type": "connection", "entity_id": con["id"],
            })
            return {"connection": con}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    @router.post("/connections/{conn_id}/respond")
    async def social_respond_connection(conn_id: str, body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        action = str(body.get("action") or "").strip().lower()
        if action not in ("accept", "reject", "cancel"):
            raise HTTPException(status_code=422, detail="action must be accept, reject, or cancel.")
        srepo = _srepo()
        try:
            con = await srepo.get_connection(conn_id)
            if not con:
                raise HTTPException(status_code=404, detail="Connection request not found.")
            if action in ("accept", "reject") and con["addressee_id"] != uid:
                raise HTTPException(status_code=403, detail="Only the recipient can accept or reject.")
            if action == "cancel" and con["requester_id"] != uid:
                raise HTTPException(status_code=403, detail="Only the requester can cancel.")
            if await srepo.is_blocked_either_way(con["requester_id"], con["addressee_id"]):
                raise HTTPException(status_code=403, detail="Blocked relationship cannot be connected.")
            status_map = {"accept": "accepted", "reject": "rejected", "cancel": "cancelled"}
            upd = await srepo.update_connection(conn_id, {"status": status_map[action]})
            if action == "accept":
                await srepo.create_notification({
                    "id": ss.new_id("ntf"), "recipient_id": con["requester_id"], "actor_id": uid,
                    "category": "connection_accepted", "title": "Connection accepted", "body": "Your connection request was accepted.",
                    "entity_type": "connection", "entity_id": conn_id,
                })
            return {"connection": upd}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    @router.delete("/connections/{conn_id}")
    async def social_remove_connection(conn_id: str, user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        srepo = _srepo()
        try:
            con = await srepo.get_connection(conn_id)
            if not con or uid not in (con["requester_id"], con["addressee_id"]):
                raise HTTPException(status_code=404, detail="Connection not found.")
            await srepo.delete_connection(conn_id)
            return {"removed": True}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    @router.get("/connections")
    async def social_list_connections(user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        srepo = _srepo()
        try:
            return {
                "connections": await srepo.list_connections_for_user(uid),
                "followers": await srepo.list_followers(uid),
                "following": await srepo.list_following(uid),
                "blocks": await srepo.list_blocks(uid),
                "mutes": await srepo.list_mutes(uid),
            }
        except Exception as exc:
            _handle_err(exc)

    @router.post("/block/{target_id}")
    async def social_block(target_id: str, user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        if target_id == uid:
            raise HTTPException(status_code=422, detail="Cannot block yourself.")
        srepo = _srepo()
        try:
            await srepo.add_block(uid, target_id)
            return {"blocked": True, "target_id": target_id}
        except Exception as exc:
            _handle_err(exc)

    @router.delete("/block/{target_id}")
    async def social_unblock(target_id: str, user: dict = Depends(get_current_user)):
        srepo = _srepo()
        try:
            await srepo.remove_block(user["user_id"], target_id)
            return {"blocked": False, "target_id": target_id}
        except Exception as exc:
            _handle_err(exc)

    @router.post("/mute/{target_id}")
    async def social_mute(target_id: str, user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        if target_id == uid:
            raise HTTPException(status_code=422, detail="Cannot mute yourself.")
        srepo = _srepo()
        try:
            await srepo.add_mute(uid, target_id)
            return {"muted": True, "target_id": target_id}
        except Exception as exc:
            _handle_err(exc)

    @router.delete("/mute/{target_id}")
    async def social_unmute(target_id: str, user: dict = Depends(get_current_user)):
        srepo = _srepo()
        try:
            await srepo.remove_mute(user["user_id"], target_id)
            return {"muted": False, "target_id": target_id}
        except Exception as exc:
            _handle_err(exc)

    # ------------------------------------------------------------------
    # 3. Learning Activity Feed
    # ------------------------------------------------------------------
    @router.post("/feed")
    async def social_post_activity(body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        _check_rate("feed_post", uid, limit=20, window_seconds=60)
        srepo = _srepo()
        atype = str(body.get("activity_type") or "resource_shared").strip().lower()
        if atype not in ss.ALLOWED_ACTIVITY_TYPES:
            raise HTTPException(status_code=422, detail="Invalid activity_type.")
        summary = ss.clean_text(body.get("summary"), 280)
        if not summary:
            raise HTTPException(status_code=422, detail="summary is required.")
        vis = str(body.get("visibility") or "public")
        if vis not in ("public", "followers", "community", "private"):
            vis = "public"
        comm_id = body.get("community_id")
        try:
            if comm_id:
                comm = await srepo.get_community(str(comm_id))
                if not comm or comm.get("is_archived"):
                    raise HTTPException(status_code=404, detail="Community not found.")
                await _require_community_role(srepo, str(comm_id), uid, "member")
            prof = await srepo.get_profile(uid)
            if prof and not prof.get("show_activity", True) and vis != "private":
                vis = "private"
            rec = await srepo.create_activity({
                "id": ss.new_id("act"), "actor_id": uid,
                "community_id": str(comm_id) if comm_id else None,
                "activity_type": atype, "visibility": vis,
                "summary": summary, "payload": {},
            })
            return {"activity": rec}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    @router.get("/feed")
    async def social_get_feed(
        scope: str = Query("discovery"),
        community_id: Optional[str] = None,
        limit: int = Query(30, ge=1, le=50),
        user: dict = Depends(get_current_user),
    ):
        uid = user["user_id"]
        srepo = _srepo()
        try:
            if community_id:
                comm = await srepo.get_community(community_id)
                if not comm or comm.get("is_archived"):
                    raise HTTPException(status_code=404, detail="Community not found.")
                if comm.get("visibility") == "private":
                    await _require_community_role(srepo, community_id, uid, "member")
            following = set(await srepo.list_following(uid))
            blocks = set(await srepo.list_blocks(uid))
            mutes = set(await srepo.list_mutes(uid))
            user_comm_ids = {c["id"] for c in await srepo.list_user_communities(uid)}
            rows = await srepo.list_activities(limit=100)
            out: List[Dict[str, Any]] = []
            for r in rows:
                actor = r["actor_id"]
                if actor != uid and (actor in blocks or actor in mutes or await srepo.is_blocked_either_way(uid, actor)):
                    continue
                r_cid = r.get("community_id")
                if community_id and r_cid != community_id:
                    continue
                if r_cid and r_cid not in user_comm_ids:
                    r_comm = await srepo.get_community(str(r_cid))
                    if not r_comm or r_comm.get("is_archived") or r_comm.get("visibility") == "private" or r.get("visibility") == "community":
                        continue
                if scope == "following" and actor != uid and actor not in following:
                    continue
                if r.get("visibility") == "private" and actor != uid:
                    continue
                if r.get("visibility") == "followers" and actor != uid and actor not in following:
                    continue
                rxns = await srepo.list_reactions(r["id"])
                cmts = await srepo.list_comments(r["id"])
                out.append({**r, "reactions_count": len(rxns), "comments_count": len(cmts)})
                if len(out) >= limit:
                    break
            return {"scope": scope, "items": out}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    @router.post("/feed/{activity_id}/react")
    async def social_react_activity(activity_id: str, body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        reaction = str(body.get("reaction") or "like").strip().lower()
        if reaction not in ("like", "celebrate", "helpful"):
            raise HTTPException(status_code=422, detail="Invalid reaction.")
        srepo = _srepo()
        try:
            act = await srepo.get_activity(activity_id)
            if not act or act.get("is_removed"):
                raise HTTPException(status_code=404, detail="Activity not found.")
            if await srepo.is_blocked_either_way(uid, act["actor_id"]):
                raise HTTPException(status_code=403, detail="Cannot react to this activity.")
            if act.get("visibility") == "private" and act["actor_id"] != uid:
                raise HTTPException(status_code=403, detail="Cannot react to a private activity.")
            if act.get("visibility") == "followers" and act["actor_id"] != uid and not await srepo.is_following(uid, act["actor_id"]):
                raise HTTPException(status_code=403, detail="Followers only.")
            if act.get("community_id"):
                comm = await srepo.get_community(str(act["community_id"]))
                if comm and comm.get("visibility") == "private":
                    await _require_community_role(srepo, str(act["community_id"]), uid, "member")
            return {"reaction": await srepo.set_reaction(activity_id, uid, reaction)}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    @router.post("/feed/{activity_id}/comments")
    async def social_comment_activity(activity_id: str, body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        await _rl("social_reply_create", uid, fallback_limit=30, window_seconds=60)
        text = ss.clean_text(body.get("body"), 600)
        if not text:
            raise HTTPException(status_code=422, detail="body is required.")
        srepo = _srepo()
        try:
            act = await srepo.get_activity(activity_id)
            if not act or act.get("is_removed"):
                raise HTTPException(status_code=404, detail="Activity not found.")
            if await srepo.is_blocked_either_way(uid, act["actor_id"]):
                raise HTTPException(status_code=403, detail="Cannot comment on this activity.")
            if act.get("visibility") == "private" and act["actor_id"] != uid:
                raise HTTPException(status_code=403, detail="Cannot comment on a private activity.")
            if act.get("visibility") == "followers" and act["actor_id"] != uid and not await srepo.is_following(uid, act["actor_id"]):
                raise HTTPException(status_code=403, detail="Followers only.")
            if act.get("community_id"):
                comm = await srepo.get_community(str(act["community_id"]))
                if comm and comm.get("visibility") == "private":
                    await _require_community_role(srepo, str(act["community_id"]), uid, "member")
            cmt = await srepo.add_comment({"id": ss.new_id("cmt"), "activity_id": activity_id, "author_id": uid, "body": text})
            if act["actor_id"] != uid:
                await srepo.create_notification({
                    "id": ss.new_id("ntf"), "recipient_id": act["actor_id"], "actor_id": uid,
                    "category": "activity_comment", "title": "New comment", "body": text[:120],
                    "entity_type": "activity", "entity_id": activity_id,
                })
            return {"comment": cmt}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    @router.get("/feed/{activity_id}/comments")
    async def social_list_comments(activity_id: str, user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        srepo = _srepo()
        try:
            act = await srepo.get_activity(activity_id)
            if not act or act.get("is_removed"):
                raise HTTPException(status_code=404, detail="Activity not found.")
            if await srepo.is_blocked_either_way(uid, act["actor_id"]):
                raise HTTPException(status_code=403, detail="Cannot view comments for this activity.")
            if act.get("visibility") == "private" and act["actor_id"] != uid:
                raise HTTPException(status_code=403, detail="Cannot view comments on a private activity.")
            if act.get("visibility") == "followers" and act["actor_id"] != uid and not await srepo.is_following(uid, act["actor_id"]):
                raise HTTPException(status_code=403, detail="Followers only.")
            if act.get("community_id"):
                comm = await srepo.get_community(str(act["community_id"]))
                if comm and comm.get("visibility") == "private":
                    await _require_community_role(srepo, str(act["community_id"]), uid, "member")
            raw = await srepo.list_comments(activity_id)
            visible = []
            for c in raw:
                if c.get("is_removed"):
                    continue
                if await srepo.is_blocked_either_way(uid, c.get("author_id", "")):
                    continue
                prof = await srepo.get_profile(c.get("author_id", ""))
                visible.append({
                    **c,
                    "author_username": prof.get("username") if prof else None,
                    "author_display_name": prof.get("display_name") if prof else "Learner",
                })
            return {"comments": visible}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    @router.delete("/feed/{activity_id}")
    async def social_delete_activity(activity_id: str, user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        srepo = _srepo()
        try:
            act = await srepo.get_activity(activity_id)
            if not act:
                raise HTTPException(status_code=404, detail="Activity not found.")
            if act["actor_id"] != uid and not await _is_admin(user):
                raise HTTPException(status_code=403, detail="Not authorised to remove this activity.")
            await srepo.update_activity(activity_id, {"is_removed": True})
            return {"removed": True}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    # ------------------------------------------------------------------
    # 4. Communities, Spaces & RBAC
    # ------------------------------------------------------------------
    @router.post("/communities")
    async def social_create_community(body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        name = ss.clean_text(body.get("name"), 80)
        if len(name) < 3:
            raise HTTPException(status_code=422, detail="Community name must be at least 3 characters.")
        slug = ss.normalize_slug(body.get("slug") or name)
        if len(slug) < 3:
            raise HTTPException(status_code=422, detail="Invalid community slug.")
        vis = str(body.get("visibility") or "public")
        if vis not in ("public", "private"):
            vis = "public"
        join_policy = str(body.get("join_policy") or ("approval" if vis == "private" else "open"))
        if join_policy not in ("open", "approval"):
            join_policy = "open"
        srepo = _srepo()
        try:
            if await srepo.find_community_by_slug(slug):
                raise HTTPException(status_code=409, detail="Community slug already exists.")
            comm = await srepo.create_community({
                "id": ss.new_id("com"), "slug": slug, "name": name,
                "description": ss.clean_text(body.get("description", ""), 600),
                "category": ss.clean_text(body.get("category") or "general", 48),
                "language": ss.clean_text(body.get("language") or "en", 16),
                "learning_level": body.get("learning_level") if body.get("learning_level") in (*ss.ALLOWED_LEVELS, "all") else "all",
                "tags": ss.clean_str_list(body.get("tags", [])),
                "visibility": vis, "join_policy": join_policy,
                "rules": ss.clean_text(body.get("rules", ""), 1000),
                "creator_id": uid,
            })
            await srepo.upsert_member({"id": ss.new_id("mem"), "community_id": comm["id"], "user_id": uid, "role": "owner", "status": "active"})
            for s_slug, s_name, s_desc in ss.DEFAULT_SPACES:
                await srepo.create_space({"id": ss.new_id("spc"), "community_id": comm["id"], "slug": s_slug, "name": s_name, "description": s_desc})
            await srepo.award_achievement(uid, "first_community")
            return {"community": comm}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    @router.get("/communities")
    async def social_list_communities(q: Optional[str] = None, category: Optional[str] = None, limit: int = Query(30, ge=1, le=50), user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        srepo = _srepo()
        try:
            comms = await srepo.list_communities(limit=100)
            out = []
            ql = (q or "").strip().lower()
            for c in comms:
                if c.get("visibility") == "private":
                    mem = await srepo.get_member(c["id"], uid)
                    if not mem or mem.get("status") != "active":
                        continue
                if category and c.get("category") != category:
                    continue
                if ql and ql not in c["name"].lower() and ql not in c.get("description", "").lower():
                    continue
                out.append(c)
                if len(out) >= limit:
                    break
            return {"communities": out}
        except Exception as exc:
            _handle_err(exc)

    @router.get("/communities/{cid}")
    async def social_get_community(cid: str, user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        srepo = _srepo()
        try:
            comm = await srepo.get_community(cid)
            if not comm or comm.get("is_archived"):
                raise HTTPException(status_code=404, detail="Community not found.")
            mem = await srepo.get_member(cid, uid)
            if comm.get("visibility") == "private" and (not mem or mem.get("status") != "active"):
                raise HTTPException(status_code=403, detail="Private community requires active membership.")
            return {
                "community": comm,
                "membership": mem,
                "spaces": await srepo.list_spaces(cid),
                "members": [m for m in await srepo.list_members(cid) if m.get("status") == "active"],
            }
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    @router.post("/communities/{cid}/join")
    async def social_join_community(cid: str, user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        _check_rate("community_join", uid, limit=20, window_seconds=60)
        srepo = _srepo()
        try:
            comm = await srepo.get_community(cid)
            if not comm or comm.get("is_archived"):
                raise HTTPException(status_code=404, detail="Community not found.")
            cur = await srepo.get_member(cid, uid)
            if cur and cur.get("status") == "banned":
                raise HTTPException(status_code=403, detail="You are banned from this community.")
            if cur and cur.get("status") == "active":
                return {"membership": cur, "already_member": True}
            if cur and cur.get("status") == "pending":
                return {"membership": cur, "pending": True}
            target_status = "pending" if (comm.get("visibility") == "private" or comm.get("join_policy") == "approval") else "active"
            mem = await srepo.upsert_member({"id": cur["id"] if cur else ss.new_id("mem"), "community_id": cid, "user_id": uid, "role": "member", "status": target_status})
            if target_status == "active":
                await srepo.award_achievement(uid, "first_community")
            return {"membership": mem}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    @router.post("/communities/{cid}/members/{target_uid}/role")
    async def social_set_member_role(cid: str, target_uid: str, body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        new_role = str(body.get("role") or "").strip().lower()
        new_status = str(body.get("status") or "").strip().lower() or None
        if new_role and new_role not in ss.ALLOWED_COMMUNITY_ROLES:
            raise HTTPException(status_code=422, detail="Invalid community role.")
        srepo = _srepo()
        try:
            actor = await _require_community_role(srepo, cid, uid, "moderator")
            actor_rank = ss.ROLE_RANK[actor["role"]]
            if new_role and ss.ROLE_RANK[new_role] >= actor_rank and actor["role"] != "owner":
                raise HTTPException(status_code=403, detail="Cannot assign a role equal to or higher than your own.")
            target = await srepo.get_member(cid, target_uid)
            if not target:
                raise HTTPException(status_code=404, detail="Member not found.")
            if ss.ROLE_RANK.get(target["role"], 0) >= actor_rank and uid != target_uid:
                raise HTTPException(status_code=403, detail="Cannot modify a member of equal or higher role.")
            if target["role"] == "owner" and (new_role != "owner" or new_status in ("banned", "left")):
                raise HTTPException(status_code=422, detail="Cannot demote or ban the community owner.")
            upd: Dict[str, Any] = {"community_id": cid, "user_id": target_uid, "role": new_role or target["role"], "status": new_status or target["status"]}
            res = await srepo.upsert_member({"id": target["id"], **upd})
            if new_status == "active" and target["status"] == "pending":
                await srepo.create_notification({
                    "id": ss.new_id("ntf"), "recipient_id": target_uid, "actor_id": uid,
                    "category": "membership_approved", "title": "Membership approved", "body": "You are now a member of the community.",
                    "entity_type": "community", "entity_id": cid,
                })
            return {"membership": res}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    @router.post("/communities/{cid}/spaces")
    async def social_create_space(cid: str, body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        srepo = _srepo()
        try:
            await _require_community_role(srepo, cid, user["user_id"], "moderator")
            name = ss.clean_text(body.get("name"), 60)
            slug = ss.normalize_slug(body.get("slug") or name)
            if len(name) < 2 or len(slug) < 2:
                raise HTTPException(status_code=422, detail="Valid space name and slug required.")
            spc = await srepo.create_space({"id": ss.new_id("spc"), "community_id": cid, "slug": slug, "name": name, "description": ss.clean_text(body.get("description", ""), 300)})
            return {"space": spc}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    # ------------------------------------------------------------------
    # 5. Discussions & Replies
    # ------------------------------------------------------------------
    @router.post("/communities/{cid}/discussions")
    async def social_create_discussion(cid: str, body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        srepo = _srepo()
        ptype = str(body.get("post_type") or "general_discussion").strip().lower()
        if ptype not in ss.ALLOWED_POST_TYPES:
            raise HTTPException(status_code=422, detail="Invalid post_type.")
        title = ss.clean_text(body.get("title"), 160)
        text = ss.clean_text(body.get("body"), 3000)
        if len(title) < 3 or not text:
            raise HTTPException(status_code=422, detail="title (3+ chars) and body are required.")
        try:
            await _require_community_role(srepo, cid, uid, "member")
            disc = await srepo.create_discussion({
                "id": ss.new_id("dsc"), "community_id": cid, "space_id": body.get("space_id"),
                "author_id": uid, "post_type": ptype, "title": title, "body": text,
                "linked_word_ids": ss.clean_str_list(body.get("linked_word_ids", []), max_items=10, max_len=64),
            })
            return {"discussion": disc, "raman_context": ss.fence_untrusted_social_text(text)}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    @router.get("/communities/{cid}/discussions")
    async def social_list_discussions(cid: str, post_type: Optional[str] = None, limit: int = Query(30, ge=1, le=50), user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        srepo = _srepo()
        try:
            comm = await srepo.get_community(cid)
            if not comm or comm.get("is_archived"):
                raise HTTPException(status_code=404, detail="Community not found.")
            if comm.get("visibility") == "private":
                await _require_community_role(srepo, cid, uid, "member")
            rows = await srepo.list_discussions(community_id=cid, limit=100)
            out = []
            for r in rows:
                if post_type and r.get("post_type") != post_type:
                    continue
                if r["author_id"] != uid and await srepo.is_blocked_either_way(uid, r["author_id"]):
                    continue
                out.append(r)
                if len(out) >= limit:
                    break
            return {"discussions": out}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    @router.post("/discussions/{did}/replies")
    async def social_reply_discussion(did: str, body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        await _rl("social_reply_create", uid, fallback_limit=30, window_seconds=60)
        text = ss.clean_text(body.get("body"), 2000)
        if not text:
            raise HTTPException(status_code=422, detail="body is required.")
        srepo = _srepo()
        try:
            disc = await srepo.get_discussion(did)
            if not disc or disc.get("is_removed"):
                raise HTTPException(status_code=404, detail="Discussion not found.")
            if disc.get("is_locked"):
                raise HTTPException(status_code=403, detail="Discussion is locked.")
            if disc["author_id"] != uid and await srepo.is_blocked_either_way(uid, disc["author_id"]):
                raise HTTPException(status_code=403, detail="Cannot reply to this discussion.")
            await _require_community_role(srepo, disc["community_id"], uid, "member")
            rep = await srepo.create_reply({
                "id": ss.new_id("rep"), "discussion_id": did,
                "parent_reply_id": body.get("parent_reply_id"), "author_id": uid, "body": text,
            })
            if disc["author_id"] != uid:
                await srepo.create_notification({
                    "id": ss.new_id("ntf"), "recipient_id": disc["author_id"], "actor_id": uid,
                    "category": "discussion_reply", "title": "New reply", "body": text[:120],
                    "entity_type": "discussion", "entity_id": did,
                })
            return {"reply": rep}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    @router.patch("/discussions/{did}/moderate")
    async def social_moderate_discussion(did: str, body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        srepo = _srepo()
        try:
            disc = await srepo.get_discussion(did)
            if not disc:
                raise HTTPException(status_code=404, detail="Discussion not found.")
            await _require_community_role(srepo, disc["community_id"], user["user_id"], "moderator")
            updates: Dict[str, Any] = {}
            for k in ("is_pinned", "is_locked", "is_removed"):
                if k in body:
                    updates[k] = bool(body[k])
            if "accepted_reply_id" in body:
                updates["accepted_reply_id"] = body["accepted_reply_id"]
            return {"discussion": await srepo.update_discussion(did, updates)}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    # ------------------------------------------------------------------
    # 6. Collaborative Collections & Community Vocabulary Packs
    # ------------------------------------------------------------------
    @router.post("/collections")
    async def social_create_shared_collection(body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        title = ss.clean_text(body.get("title"), 100)
        if len(title) < 2:
            raise HTTPException(status_code=422, detail="title is required.")
        vis = str(body.get("visibility") or "public")
        if vis not in ("private", "friends", "community", "public"):
            vis = "public"
        # Strip any private notes or FSRS fields from shared word items!
        raw_items = body.get("word_items") if isinstance(body.get("word_items"), list) else []
        safe_items = [
            {"headword": ss.clean_text(it.get("headword"), 100), "word_id": it.get("word_id"), "note": ss.clean_text(it.get("note", ""), 200)}
            for it in raw_items[:200] if isinstance(it, dict) and ss.clean_text(it.get("headword"), 100)
        ]
        srepo = _srepo()
        try:
            source_cid = body.get("source_collection_id")
            if source_cid:
                src = await get_pv_repo().get_collection(uid, str(source_cid))
                if not src:
                    raise HTTPException(status_code=403, detail="Source personal collection not owned by caller.")
            comm_id = body.get("community_id")
            if comm_id:
                await _require_community_role(srepo, str(comm_id), uid, "member")
            col = await srepo.create_shared_collection({
                "id": ss.new_id("scol"), "owner_id": uid,
                "source_collection_id": str(source_cid) if source_cid else None,
                "community_id": str(comm_id) if comm_id else None,
                "title": title, "description": ss.clean_text(body.get("description", ""), 600),
                "visibility": vis, "word_items": safe_items,
            })
            await srepo.upsert_collaborator({"id": ss.new_id("clb"), "collection_id": col["id"], "user_id": uid, "role": "owner", "subscribed": True})
            await srepo.award_achievement(uid, "first_collection_shared")
            return {"collection": col}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    @router.get("/collections")
    async def social_list_shared_collections(user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        srepo = _srepo()
        try:
            rows = await srepo.list_shared_collections(limit=50)
            user_comm_ids = {c["id"] for c in await srepo.list_user_communities(uid)}
            out = []
            for c in rows:
                owner = c["owner_id"]
                if owner != uid and await srepo.is_blocked_either_way(uid, owner):
                    continue
                if owner == uid or c["visibility"] == "public":
                    out.append(c)
                elif c["visibility"] == "community" and c.get("community_id") in user_comm_ids:
                    out.append(c)
                elif await srepo.get_collaborator(c["id"], uid):
                    out.append(c)
            return {"collections": out}
        except Exception as exc:
            _handle_err(exc)

    @router.post("/collections/{cid}/collaborators")
    async def social_invite_collaborator(cid: str, body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        _check_rate("collection_invite", uid, limit=30, window_seconds=60)
        target_uid = str(body.get("user_id") or "").strip()
        role = str(body.get("role") or "viewer").strip().lower()
        if not target_uid or role not in ("editor", "contributor", "viewer"):
            raise HTTPException(status_code=422, detail="Valid user_id and role required.")
        srepo = _srepo()
        try:
            col = await srepo.get_shared_collection(cid)
            if not col:
                raise HTTPException(status_code=404, detail="Shared collection not found.")
            if await srepo.is_blocked_either_way(uid, target_uid):
                raise HTTPException(status_code=403, detail="Cannot invite blocked user.")
            actor = await srepo.get_collaborator(cid, uid)
            if not actor or actor["role"] not in ("owner", "editor"):
                raise HTTPException(status_code=403, detail="Only owners or editors can invite collaborators.")
            clb = await srepo.upsert_collaborator({"id": ss.new_id("clb"), "collection_id": cid, "user_id": target_uid, "role": role, "subscribed": True})
            await srepo.create_notification({
                "id": ss.new_id("ntf"), "recipient_id": target_uid, "actor_id": uid,
                "category": "collection_invite", "title": "Collection invitation", "body": f"Invited as {role} to {col['title']}.",
                "entity_type": "shared_collection", "entity_id": cid,
            })
            return {"collaborator": clb}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    @router.delete("/collections/{cid}/collaborators/{target_uid}")
    async def social_revoke_collaborator(cid: str, target_uid: str, user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        srepo = _srepo()
        try:
            col = await srepo.get_shared_collection(cid)
            if not col:
                raise HTTPException(status_code=404, detail="Shared collection not found.")
            if target_uid == col["owner_id"]:
                raise HTTPException(status_code=422, detail="Cannot remove the collection owner.")
            actor = await srepo.get_collaborator(cid, uid)
            if uid != target_uid and (not actor or actor["role"] not in ("owner", "editor")):
                raise HTTPException(status_code=403, detail="Only owners, editors, or the collaborator may revoke access.")
            removed = await srepo.remove_collaborator(cid, target_uid)
            return {"revoked": removed, "collection_id": cid, "user_id": target_uid}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    @router.post("/collections/{cid}/copy")
    async def social_copy_collection_to_personal(cid: str, user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        srepo = _srepo()
        try:
            col = await srepo.get_shared_collection(cid)
            if not col:
                raise HTTPException(status_code=404, detail="Shared collection not found.")
            if col["visibility"] == "private" and col["owner_id"] != uid and not await srepo.get_collaborator(cid, uid):
                raise HTTPException(status_code=403, detail="Not authorised to copy this collection.")
            pv_repo = get_pv_repo()
            now = ss.now_iso()
            new_col = await pv_repo.create_collection({
                "id": pv.new_id("pcol"), "user_id": uid, "name": col["title"][:80],
                "description": f"Copied from shared collection (no private notes or FSRS history copied).",
                "icon": "book-open-variant", "color": "#C5A059",
                "is_archived": False, "created_at": now, "updated_at": now,
            })
            copied = 0
            for it in col.get("word_items", []):
                hw = ss.clean_text(it.get("headword"), 120)
                if not hw:
                    continue
                norm = pv.normalize_key(hw)
                entry = await pv_repo.find_entry_by_norm(uid, norm)
                if not entry:
                    entry = await pv_repo.create_entry({
                        "id": pv.new_id("pve"), "user_id": uid, "word_id": it.get("word_id"),
                        "headword": hw, "normalized_key": norm, "source": "shared_collection",
                        "personal_meaning": None, "personal_notes": None, "personal_example": None,
                        "mnemonic": None, "is_favourite": False, "is_archived": False,
                        "last_accessed_at": None, "created_at": now, "updated_at": now,
                    })
                await pv_repo.add_collection_item({"collection_id": new_col["id"], "entry_id": entry["id"], "position": copied, "added_at": now})
                copied += 1
            return {"personal_collection": new_col, "copied_words": copied, "fsrs_history_copied": False}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    @router.post("/communities/{cid}/packs")
    async def social_create_pack(cid: str, body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        srepo = _srepo()
        try:
            await _require_community_role(srepo, cid, uid, "member")
            title = ss.clean_text(body.get("title"), 100)
            slug = ss.normalize_slug(body.get("slug") or title)
            if len(title) < 3 or len(slug) < 3:
                raise HTTPException(status_code=422, detail="Valid pack title and slug required.")
            # Community packs can NEVER self-promote to official_exam_verified or bypass pending_review!
            pack = await srepo.create_pack({
                "id": ss.new_id("cpk"), "community_id": cid, "slug": slug, "title": title,
                "description": ss.clean_text(body.get("description", ""), 600),
                "provenance": "community_contributed",
                "review_status": "pending_review",
                "word_items": body.get("word_items") if isinstance(body.get("word_items"), list) else [],
                "created_by": uid,
            })
            await srepo.award_achievement(uid, "pack_creator")
            return {"pack": pack}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    @router.get("/communities/{cid}/packs")
    async def social_list_packs(cid: str, user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        srepo = _srepo()
        try:
            comm = await srepo.get_community(cid)
            if not comm or comm.get("is_archived"):
                raise HTTPException(status_code=404, detail="Community not found.")
            mem = await srepo.get_member(cid, uid)
            if mem and mem.get("status") == "banned":
                raise HTTPException(status_code=403, detail="You are banned from this community.")
            if comm.get("visibility") == "private":
                await _require_community_role(srepo, cid, uid, "member")
            return {"packs": await srepo.list_packs(community_id=cid)}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    @router.get("/communities/{cid}/packs/{pack_id}/access")
    async def social_check_pack_access(cid: str, pack_id: str, user: dict = Depends(get_current_user)):
        """Offline pack revocation check executed on reconnect.

        Does NOT claim remote erasure while offline; tells the client whether the pack
        remains authorized for updates/new downloads or must be invalidated on reconnect.
        """
        uid = user["user_id"]
        srepo = _srepo()
        try:
            comm = await srepo.get_community(cid)
            pack = await srepo.get_pack(pack_id)
            if not comm or not pack or pack.get("community_id") != cid:
                return {"authorized": False, "reason": "not_found", "invalidate_cached": True}
            if comm.get("is_archived"):
                return {"authorized": False, "reason": "community_archived", "invalidate_cached": comm.get("visibility") == "private"}
            mem = await srepo.get_member(cid, uid)
            if mem and mem.get("status") == "banned":
                return {"authorized": False, "reason": "member_banned", "invalidate_cached": True}
            if comm.get("visibility") == "private" and (not mem or mem.get("status") != "active"):
                return {"authorized": False, "reason": "membership_revoked", "invalidate_cached": True}
            return {
                "authorized": True,
                "reason": "ok",
                "invalidate_cached": False,
                "pack_version": pack.get("version", 1),
                "review_status": pack.get("review_status"),
            }
        except Exception as exc:
            _handle_err(exc)

    # ------------------------------------------------------------------
    # 7. Challenges, Leaderboards & Achievements
    # ------------------------------------------------------------------
    @router.post("/challenges")
    async def social_create_challenge(body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        _check_rate("challenge_create", user["user_id"], limit=10, window_seconds=60)
        game_id = str(body.get("game_id") or "").strip().lower()
        if game_id not in ss.ALLOWED_GAMES:
            raise HTTPException(status_code=422, detail=f"game_id must be one of the {len(ss.ALLOWED_GAMES)} supported Vocabist games.")
        fmt = str(body.get("challenge_format") or "community_individual").strip().lower()
        if fmt not in ss.ALLOWED_CHALLENGE_FORMATS:
            fmt = "community_individual"
        title = ss.clean_text(body.get("title"), 100)
        if len(title) < 3:
            raise HTTPException(status_code=422, detail="title is required.")
        ends_at = str(body.get("ends_at") or "2099-12-31T23:59:59+00:00")
        srepo = _srepo()
        try:
            comm_id = body.get("community_id")
            if comm_id:
                comm = await srepo.get_community(str(comm_id))
                if not comm or comm.get("is_archived"):
                    raise HTTPException(status_code=404, detail="Community not found.")
                await _require_community_role(srepo, str(comm_id), user["user_id"], "member")
            ch = await srepo.create_challenge({
                "id": ss.new_id("chl"), "title": title, "game_id": game_id,
                "challenge_format": fmt, "community_id": str(comm_id) if comm_id else None,
                "word_ids": ss.clean_str_list(body.get("word_ids", []), max_items=50, max_len=64),
                "starts_at": ss.now_iso(), "ends_at": ends_at, "created_by": user["user_id"],
            })
            return {"challenge": ch}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    @router.get("/challenges")
    async def social_list_challenges(user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        srepo = _srepo()
        try:
            rows = await srepo.list_challenges(limit=50)
            user_comm_ids = {c["id"] for c in await srepo.list_user_communities(uid)}
            out = []
            for ch in rows:
                cid = ch.get("community_id")
                if cid and cid not in user_comm_ids:
                    comm = await srepo.get_community(str(cid))
                    if comm and comm.get("visibility") == "private":
                        continue
                out.append(ch)
            return {"challenges": out}
        except Exception as exc:
            _handle_err(exc)

    @router.post("/challenges/{chid}/join")
    async def social_join_challenge(chid: str, user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        _check_rate("challenge_join", uid, limit=30, window_seconds=60)
        srepo = _srepo()
        try:
            ch = await srepo.get_challenge(chid)
            if not ch:
                raise HTTPException(status_code=404, detail="Challenge not found.")
            if ch.get("status") != "active":
                raise HTTPException(status_code=409, detail="Challenge is not active.")
            ends_dt = ss.parse_iso_dt(ch.get("ends_at"))
            now_dt = ss.parse_iso_dt(ss.now_iso())
            if ends_dt and now_dt and now_dt > ends_dt:
                raise HTTPException(status_code=409, detail="Challenge has ended.")
            if ch.get("community_id"):
                comm = await srepo.get_community(str(ch["community_id"]))
                if comm and comm.get("visibility") == "private":
                    await _require_community_role(srepo, str(ch["community_id"]), uid, "member")
            part = await srepo.join_challenge({"id": ss.new_id("cpa"), "challenge_id": chid, "user_id": uid, "community_id": ch.get("community_id")})
            await srepo.award_achievement(uid, "challenge_participant")
            return {"participant": part}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    @router.post("/challenges/{chid}/results")
    async def social_submit_challenge_result(chid: str, body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        _check_rate("challenge_submit", uid, limit=30, window_seconds=60)
        idem = ss.clean_text(body.get("idempotency_key"), 160)
        if len(idem) < 8:
            raise HTTPException(status_code=422, detail="idempotency_key (8+ chars) is required.")
        correct = body.get("correct_count")
        total = body.get("total_count")
        dur = body.get("duration_ms", 0)
        if (
            isinstance(correct, bool) or isinstance(total, bool) or isinstance(dur, bool)
            or not isinstance(correct, int) or not isinstance(total, int)
            or not isinstance(dur, int) or dur < 0
            or total <= 0 or correct < 0 or correct > total
        ):
            raise HTTPException(status_code=422, detail="Invalid correct_count/total_count/duration_ms.")
        srepo = _srepo()
        try:
            ch = await srepo.get_challenge(chid)
            if not ch:
                raise HTTPException(status_code=404, detail="Challenge not found.")
            if ch.get("status") != "active":
                raise HTTPException(status_code=409, detail="Challenge is not active.")
            ends_dt = ss.parse_iso_dt(ch.get("ends_at"))
            now_dt = ss.parse_iso_dt(ss.now_iso())
            if ends_dt and now_dt and now_dt > ends_dt:
                raise HTTPException(status_code=409, detail="Challenge has ended.")
            if not await srepo.is_challenge_participant(chid, uid):
                raise HTTPException(status_code=403, detail="Join the challenge before submitting results.")
            if ch.get("community_id"):
                comm = await srepo.get_community(str(ch["community_id"]))
                if comm and comm.get("visibility") == "private":
                    await _require_community_role(srepo, str(ch["community_id"]), uid, "member")
            dup = await srepo.find_challenge_result_by_key(chid, uid, idem)
            if dup:
                return {"result": dup, "duplicate": True, "xp_status": "deferred_owner_rpc_pending"}
            # Never trust client-submitted score or XP!
            score = ss.compute_server_challenge_score(correct, total, dur)
            rec = await srepo.record_challenge_result({
                "id": ss.new_id("crs"), "challenge_id": chid, "user_id": uid, "idempotency_key": idem,
                "correct_count": correct, "total_count": total, "duration_ms": dur,
                "server_score": score, "xp_status": "deferred_owner_rpc_pending",
            })
            return {"result": rec, "duplicate": False, "client_score_ignored": True, "fsrs_modified": False, "xp_status": "deferred_owner_rpc_pending"}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    @router.get("/leaderboards")
    async def social_leaderboard(challenge_id: Optional[str] = None, limit: int = Query(25, ge=1, le=50), user: dict = Depends(get_current_user)):
        srepo = _srepo()
        try:
            results = await srepo.list_challenge_results(challenge_id=challenge_id)
            totals: Dict[str, int] = {}
            for r in results:
                totals[r["user_id"]] = totals.get(r["user_id"], 0) + int(r.get("server_score") or 0)
            board = []
            for uid_row, pts in sorted(totals.items(), key=lambda kv: kv[1], reverse=True):
                prof = await srepo.get_profile(uid_row)
                if prof and not prof.get("show_in_rankings", True):
                    continue
                board.append({
                    "user_id": uid_row,
                    "username": prof["username"] if prof else None,
                    "display_name": prof["display_name"] if prof else "Learner",
                    "score": pts,
                })
                if len(board) >= limit:
                    break
            return {"leaderboard": board, "fsrs_exposed": False, "xp_status": "deferred_owner_rpc_pending"}
        except Exception as exc:
            _handle_err(exc)

    # ------------------------------------------------------------------
    # 8. Notifications, Mentorships & Minimal 1:1 DMs
    # ------------------------------------------------------------------
    @router.get("/notifications")
    async def social_list_notifications(user: dict = Depends(get_current_user)):
        srepo = _srepo()
        try:
            rows = await srepo.list_notifications(user["user_id"])
            return {"notifications": rows, "unread": sum(1 for n in rows if not n.get("is_read"))}
        except Exception as exc:
            _handle_err(exc)

    @router.post("/notifications/{nid}/read")
    async def social_mark_notif_read(nid: str, user: dict = Depends(get_current_user)):
        srepo = _srepo()
        try:
            return {"read": await srepo.mark_notification_read(user["user_id"], nid)}
        except Exception as exc:
            _handle_err(exc)

    @router.post("/notifications/read-all")
    async def social_mark_all_read(user: dict = Depends(get_current_user)):
        srepo = _srepo()
        try:
            return {"updated": await srepo.mark_all_notifications_read(user["user_id"])}
        except Exception as exc:
            _handle_err(exc)

    @router.post("/mentorships/request/{mentor_id}")
    async def social_request_mentorship(mentor_id: str, body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        if mentor_id == uid:
            raise HTTPException(status_code=422, detail="Cannot request mentorship from yourself.")
        srepo = _srepo()
        try:
            if await srepo.is_blocked_either_way(uid, mentor_id):
                raise HTTPException(status_code=403, detail="Cannot request mentorship from this user.")
            m = await srepo.upsert_mentorship({
                "id": ss.new_id("mnt"), "mentor_id": mentor_id, "learner_id": uid,
                "status": "pending", "share_progress_consent": False,
                "note": ss.clean_text(body.get("note", ""), 300),
            })
            return {"mentorship": m}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    @router.patch("/mentorships/{mid}")
    async def social_update_mentorship(mid: str, body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        srepo = _srepo()
        try:
            m = await srepo.get_mentorship(mid)
            if not m or uid not in (m["mentor_id"], m["learner_id"]):
                raise HTTPException(status_code=404, detail="Mentorship not found.")
            updates: Dict[str, Any] = {}
            if "status" in body and body["status"] in ("accepted", "rejected", "ended"):
                updates["status"] = body["status"]
            # Only the learner may grant or revoke progress-sharing consent!
            if "share_progress_consent" in body:
                if uid != m["learner_id"]:
                    raise HTTPException(status_code=403, detail="Only the learner controls progress-sharing consent.")
                updates["share_progress_consent"] = bool(body["share_progress_consent"])
            return {"mentorship": await srepo.update_mentorship(mid, updates)}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    @router.post("/messages/{recipient_id}")
    async def social_send_dm(recipient_id: str, body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        _check_rate("dm_send", uid, limit=30, window_seconds=60)
        if recipient_id == uid:
            raise HTTPException(status_code=422, detail="Cannot message yourself.")
        text = ss.clean_text(body.get("body"), 1000)
        if not text:
            raise HTTPException(status_code=422, detail="body is required.")
        srepo = _srepo()
        try:
            if await srepo.is_blocked_either_way(uid, recipient_id):
                raise HTTPException(status_code=403, detail="Cannot message this learner.")
            rprof = await srepo.get_profile(recipient_id)
            if rprof:
                pol = rprof.get("allow_messages", "connections")
                if pol == "none":
                    raise HTTPException(status_code=403, detail="This learner does not accept direct messages.")
                if pol == "connections":
                    con = await srepo.get_connection_between(uid, recipient_id)
                    if not con or con.get("status") != "accepted":
                        raise HTTPException(status_code=403, detail="Only accepted connections can message this learner.")
            msg = await srepo.send_dm({"id": ss.new_id("dm"), "sender_id": uid, "recipient_id": recipient_id, "body": text})
            return {"message": msg, "e2ee": False}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    @router.get("/messages/{peer_id}")
    async def social_list_dms(peer_id: str, limit: int = Query(50, ge=1, le=100), user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        srepo = _srepo()
        try:
            if await srepo.is_blocked_either_way(uid, peer_id):
                raise HTTPException(status_code=403, detail="Conversation unavailable.")
            return {"messages": await srepo.list_dms(uid, peer_id, limit=limit), "e2ee": False}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    # ------------------------------------------------------------------
    # 9. Reporting & Auditable Moderation Queue
    # ------------------------------------------------------------------
    @router.post("/reports")
    async def social_create_report(body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        _check_rate("report_create", uid, limit=15, window_seconds=60)
        target_type = str(body.get("target_type") or "").strip().lower()
        target_id = ss.clean_text(body.get("target_id"), 120)
        reason = str(body.get("reason") or "").strip().lower()
        if target_type not in ss.ALLOWED_REPORT_TARGETS or not target_id or reason not in ss.ALLOWED_REPORT_REASONS:
            raise HTTPException(status_code=422, detail="Invalid report target_type, target_id, or reason.")
        srepo = _srepo()
        try:
            existing = await srepo.list_reports(status="pending", limit=100)
            for er in existing:
                if er.get("reporter_id") == uid and er.get("target_type") == target_type and er.get("target_id") == target_id:
                    raise HTTPException(status_code=409, detail="You already have a pending report for this item.")
            rep = await srepo.create_report({
                "id": ss.new_id("rpt"), "reporter_id": uid,
                "target_type": target_type, "target_id": target_id,
                "reason": reason, "context": ss.clean_text(body.get("context", ""), 1000),
            })
            return {"report": rep}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    @router.get("/moderation/reports")
    async def social_list_reports(status: Optional[str] = "pending", user: dict = Depends(get_current_user)):
        if not await _is_admin(user):
            raise HTTPException(status_code=403, detail="Moderator/admin access required.")
        srepo = _srepo()
        try:
            return {"reports": await srepo.list_reports(status=status)}
        except Exception as exc:
            _handle_err(exc)

    @router.post("/moderation/reports/{report_id}/resolve")
    async def social_resolve_report(report_id: str, body: Dict[str, Any] = Body(...), user: dict = Depends(get_current_user)):
        if not await _is_admin(user):
            raise HTTPException(status_code=403, detail="Moderator/admin access required.")
        action = str(body.get("action") or "").strip().lower()
        if action == "restrict":
            # SEC-10 / OI-06: "restrict" changed nothing about the user while marking the report actioned.
            # It is refused until a real, enforced and audited restriction exists (blueprint P6).
            raise HTTPException(status_code=422, detail={
                "code": "restrict_not_available",
                "message": "Restricting a user is not available. Remove the content or escalate the report."})
        if action not in ("dismiss", "remove_content", "escalate"):
            raise HTTPException(status_code=422, detail="action must be dismiss, remove_content, or escalate.")
        note = ss.clean_text(body.get("note", ""), 500)
        srepo = _srepo()
        try:
            rep = await srepo.get_report(report_id)
            if not rep:
                raise HTTPException(status_code=404, detail="Report not found.")
            if rep.get("status") in ("dismissed", "actioned"):
                raise HTTPException(status_code=409, detail="Report has already been resolved.")
            if action == "remove_content" and rep.get("target_type") not in ("activity", "discussion"):
                # only these two can be removed by the backend today; anything else must not read as "actioned"
                raise HTTPException(status_code=422, detail={
                    "code": "removal_not_supported",
                    "message": f"Content of type {rep.get('target_type')!r} cannot be removed automatically. Escalate it."})
            status_map = {"dismiss": "dismissed", "remove_content": "actioned", "escalate": "escalated"}
            upd = await srepo.update_report(report_id, {"status": status_map[action], "assigned_to": user["user_id"], "resolution_note": note})
            if action == "remove_content":
                if rep["target_type"] == "activity":
                    await srepo.update_activity(rep["target_id"], {"is_removed": True})
                elif rep["target_type"] == "discussion":
                    await srepo.update_discussion(rep["target_id"], {"is_removed": True})
            audit = await srepo.add_moderation_audit({
                "id": ss.new_id("mad"), "report_id": report_id, "moderator_id": user["user_id"],
                "action": action, "target_type": rep["target_type"], "target_id": rep["target_id"], "note": note,
            })
            return {"report": upd, "audit": audit}
        except HTTPException:
            raise
        except Exception as exc:
            _handle_err(exc)

    # ------------------------------------------------------------------
    # 10. Unified Social Search & Discovery
    # ------------------------------------------------------------------
    @router.get("/discover")
    async def social_discover(q: Optional[str] = None, level: Optional[str] = None, user: dict = Depends(get_current_user)):
        uid = user["user_id"]
        await _rl("social_discover", uid, fallback_limit=60, window_seconds=60)
        ql = (q or "").strip().lower()
        srepo = _srepo()
        try:
            profiles = await srepo.list_profiles(limit=100)
            learners = []
            mentors = []
            for p in profiles:
                if p["user_id"] == uid or p.get("profile_visibility") == "private":
                    continue
                if await srepo.is_blocked_either_way(uid, p["user_id"]):
                    continue
                if level and p.get("learning_level") != level:
                    continue
                if ql and ql not in p["username"].lower() and ql not in p["display_name"].lower() and not any(ql in i.lower() for i in p.get("interests", [])):
                    continue
                san = ss.sanitize_public_profile(p, viewer_id=uid)
                learners.append(san)
                if p.get("is_mentor"):
                    mentors.append(san)
            comms = [c for c in await srepo.list_communities(limit=50) if c.get("visibility") == "public" and (not ql or ql in c["name"].lower())]
            cols = []
            for c in await srepo.list_shared_collections(limit=50):
                if c.get("visibility") != "public":
                    continue
                if c["owner_id"] != uid and await srepo.is_blocked_either_way(uid, c["owner_id"]):
                    continue
                if ql and ql not in c["title"].lower():
                    continue
                cols.append(c)
            user_comm_ids = {c["id"] for c in await srepo.list_user_communities(uid)}
            chals = []
            for c in await srepo.list_challenges(limit=30):
                cid = c.get("community_id")
                if cid and cid not in user_comm_ids:
                    comm = await srepo.get_community(str(cid))
                    if comm and comm.get("visibility") == "private":
                        continue
                if ql and ql not in c["title"].lower():
                    continue
                chals.append(c)
            return {"learners": learners[:20], "mentors": mentors[:10], "communities": comms[:20], "collections": cols[:20], "challenges": chals[:20]}
        except Exception as exc:
            _handle_err(exc)

    return router
