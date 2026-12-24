"""PostgreSQL-backed ranked and casual matchmaking."""
import json, time
from typing import Optional
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from ..auth import decode_token
from ..state import coordination, session_manager
from ..telemetry import event
from ..rate_limit import limiter

router = APIRouter(prefix='/queue', tags=['queue'])
_QUEUE_TTL = _MATCH_TTL = 120
QUEUE_TYPES = {'ranked', 'casual_random', 'casual_choice'}

def _queue_username(pid, supplied):
    name = (supplied or '').strip()
    return name or (('Guest ' + pid[7:12].upper()) if pid.startswith('player_') else pid[:8])

def _claim_or_enqueue(queue_type, pid, username, time_seconds=900, increment_seconds=0):
    now = time.time()
    with coordination.transaction() as cur:
        # One matcher per queue at a time.  With row locks alone, two players
        # joining at the same instant each missed the other's uncommitted row
        # (or deadlocked deleting each other's locked rows) and then both
        # waited until their entries expired.
        cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ('matchmaking:' + queue_type,))
        cur.execute("DELETE FROM wc_matchmaking_queue WHERE expires_at<=%s", (now,))
        cur.execute("""SELECT player_id,username,joined_at FROM wc_matchmaking_queue
          WHERE queue_type=%s AND player_id<>%s AND time_seconds=%s AND increment_seconds=%s
          ORDER BY joined_at LIMIT 1""",
          (queue_type,pid,time_seconds,increment_seconds))
        opponent = cur.fetchone()
        cur.execute("SELECT joined_at FROM wc_matchmaking_queue WHERE queue_type=%s AND player_id=%s", (queue_type,pid))
        mine = cur.fetchone(); my_joined = float(mine['joined_at']) if mine else now
        if opponent:
            cur.execute("DELETE FROM wc_matchmaking_queue WHERE queue_type=%s AND player_id IN (%s,%s)", (queue_type,pid,opponent['player_id']))
            return {'other_pid':opponent['player_id'],'other_username':opponent['username'],
              'my_joined_at':my_joined,'other_joined_at':float(opponent['joined_at']),
              'time_seconds':time_seconds,'increment_seconds':increment_seconds}
        cur.execute("""INSERT INTO wc_matchmaking_queue
          (queue_type,player_id,username,time_seconds,increment_seconds,joined_at,expires_at)
          VALUES(%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(queue_type,player_id) DO UPDATE SET
          username=EXCLUDED.username,expires_at=EXCLUDED.expires_at""",
          (queue_type,pid,username,time_seconds,increment_seconds,my_joined,now+_QUEUE_TTL))
    return None

def _consume_match(queue_type, pid):
    with coordination.transaction() as cur:
        cur.execute("DELETE FROM wc_match_results WHERE queue_type=%s AND player_id=%s AND expires_at>%s RETURNING payload", (queue_type,pid,time.time()))
        row=cur.fetchone(); return dict(row['payload']) if row else None

def _require_ranked_identity(request, queue_type, player_id):
    if queue_type != 'ranked': return
    token=request.headers.get('Authorization','').removeprefix('Bearer ').strip()
    payload=decode_token(token) if token else None
    if not payload: raise HTTPException(401,'Ranked queue requires a logged-in account')
    if payload.get('sub') != player_id: raise HTTPException(403,'Queue player does not match authenticated account')

def _try_match(queue_type,pid,username,time_seconds=900,increment_seconds=0):
    result=_claim_or_enqueue(queue_type,pid,username,time_seconds,increment_seconds)
    if not result: return None
    op,ou=result['other_pid'],result['other_username']
    if result['my_joined_at'] <= result['other_joined_at']:
        wp,bp,wu,bu,myc,theirc=pid,op,username,ou,'white','black'
    else: wp,bp,wu,bu,myc,theirc=op,pid,ou,username,'black','white'
    session=session_manager.create_session(); session.game_type=queue_type
    session.initial_time_seconds=result['time_seconds']; session.increment_seconds=result['increment_seconds']
    wa,wc,wt=session.add_player(wp); ba,bc,bt=session.add_player(bp)
    if not (wa and ba and wc=='white' and bc=='black'): raise RuntimeError('Could not reserve matchmaking session seats')
    session.white_username,session.black_username=wu,bu; session.touch(); session_manager.save(session)
    payload={'session_id':session.session_id,'player_color':theirc,'player_token':wt if theirc=='white' else bt}
    with coordination.transaction() as cur:
        cur.execute("""INSERT INTO wc_match_results(queue_type,player_id,payload,expires_at)
          VALUES(%s,%s,%s::jsonb,%s) ON CONFLICT(queue_type,player_id) DO UPDATE SET payload=EXCLUDED.payload,expires_at=EXCLUDED.expires_at""",
          (queue_type,op,json.dumps(payload),time.time()+_MATCH_TTL))
    event('matchmaking.matched',queue=queue_type,session_id=session.session_id,white_player=wp,black_player=bp)
    return {'matched':True,'session_id':session.session_id,'player_color':myc,'player_token':wt if myc=='white' else bt}

class JoinQueueBody(BaseModel):
    player_id:str; username:Optional[str]=None; time_seconds:int=900; increment_seconds:int=0

@router.post('/{queue_type}')
@limiter.limit('30/minute')
def join_queue(request:Request,queue_type:str,body:JoinQueueBody):
    if queue_type not in QUEUE_TYPES: raise HTTPException(400,'Invalid queue type')
    _require_ranked_identity(request,queue_type,body.player_id)
    if body.time_seconds not in (60,180,300,600,900,1800) or body.increment_seconds not in (0,1,2,3,5,10,15,30): raise HTTPException(400,'Unsupported time control')
    pending=_consume_match(queue_type,body.player_id)
    if pending: return {'matched':True,**pending}
    return _try_match(queue_type,body.player_id,_queue_username(body.player_id,body.username),body.time_seconds,body.increment_seconds) or {'matched':False}

@router.get('/{queue_type}/status')
def queue_status(request:Request,queue_type:str,player_id:str):
    if queue_type not in QUEUE_TYPES: raise HTTPException(400,'Invalid queue type')
    _require_ranked_identity(request,queue_type,player_id); pending=_consume_match(queue_type,player_id)
    if pending: return {'in_queue':True,'matched':True,**pending}
    with coordination.transaction() as cur:
        cur.execute("""SELECT username,time_seconds,increment_seconds FROM wc_matchmaking_queue
          WHERE queue_type=%s AND player_id=%s AND expires_at>%s""",(queue_type,player_id,time.time()))
        mine=cur.fetchone()
    if not mine: return {'in_queue':False,'matched':False}
    # Each poll is also a match attempt (and keeps the entry alive), so a
    # waiting player is paired as soon as anyone compatible is queued.
    result=_try_match(queue_type,player_id,mine['username'],int(mine['time_seconds']),int(mine['increment_seconds']))
    if result: return {'in_queue':True,**result}
    return {'in_queue':True,'matched':False}

@router.delete('/{queue_type}')
def leave_queue(request:Request,queue_type:str,player_id:str):
    if queue_type not in QUEUE_TYPES: raise HTTPException(400,'Invalid queue type')
    _require_ranked_identity(request,queue_type,player_id)
    with coordination.transaction() as cur:
        cur.execute("DELETE FROM wc_matchmaking_queue WHERE queue_type=%s AND player_id=%s",(queue_type,player_id))
        cur.execute("DELETE FROM wc_match_results WHERE queue_type=%s AND player_id=%s",(queue_type,player_id))
    event('matchmaking.left',queue=queue_type,player_id=player_id); return {'ok':True}
