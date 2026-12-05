import base64
import io
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import unquote, urlparse

import httpx
from hiro import Client
from hiro.client.events.friend import FriendMessage
from hiro.client.events.group import GroupMessage
from hiro.client.message import elems
from hiro.client.message.types import Element as HiroElement

from ..hyperogger import Logger
from ..onebot import events as onebot_events
from ..onebot import segments as seg
from ..onebot.events import FileInfo
from ..onebot.models import TargetInfo
from ..onebot.segments import Dice, DiceData, GreyTips, JsonData, Node, Rps, RpsData
from .infomgr import MsgInfo, info_mgr

RPS_FACE_ID = 359
DICE_FACE_ID = 358

if TYPE_CHECKING:
    from ..protocol import HiroProtocol
else:
    HiroProtocol = Any

logger = Logger.fetch("hirocorebot").name_custom("hirocorebot.transformer")


async def to_onebot_msg(
    adp: HiroProtocol,
    event: GroupMessage | FriendMessage | None = None,
    msg: MsgInfo | None = None,
) -> list[seg.SegmentUnion]:
    new: list[seg.SegmentUnion] = []
    if event:
        msgc = event.msg_chain
    elif msg:
        msgc = msg.raw_msg
    else:
        return []  # 特喵的泥啥也不给我
    for i in msgc:
        if isinstance(i, elems.Text):
            new.append(seg.Text(data=seg.TextData(text=i.text)))
        elif isinstance(i, elems.Quote):
            if event and isinstance(event, GroupMessage):
                info = MsgInfo(
                    scene_type="group",
                    scene_id=event.grp_id,
                    uin=i.uin,
                    uid=i.uid,
                    timestamp=i.timestamp,
                    seq=i.seq,
                )
                msgid = await info_mgr.msgid_mgr.search(info)
                if not msgid:
                    msgid = await info_mgr.msgid_mgr.add(info)
            else:
                assert msg
                msgid = await info_mgr.msgid_mgr.search(
                    MsgInfo(
                        scene_type=msg.scene_type,
                        scene_id=msg.scene_id,
                        uin=i.uin,
                        uid=i.uid,
                        timestamp=i.timestamp,
                        seq=i.seq,
                    )
                )
            new.append(seg.Reply(data=seg.ReplyData(id=str(msgid))))

        elif isinstance(i, elems.AtAll):
            new.append(seg.At(data=seg.AtData(qq="all")))
        elif isinstance(i, elems.At):
            if new and isinstance(new[-1], seg.Reply):
                continue
            if not await info_mgr.uid_mgr.is_exist(i.uid):
                await info_mgr.uid_mgr.add(i.uid, i.uin)
            new.append(seg.At(data=seg.AtData(qq=str(i.uin))))
        elif isinstance(i, elems.Image):
            new.append(seg.Image(data=seg.ImageData(file=i.url, url=i.url, summary=i.text, is_emoji=i.is_emoji)))
        elif isinstance(i, elems.Video):
            new.append(seg.Video(data=seg.VideoData(file=i.url, url=i.url)))
        elif isinstance(i, elems.Audio):
            new.append(seg.Record(data=seg.RecordData(file=i.url, url=i.url)))
        elif isinstance(i, elems.Emoji):
            if i.id == RPS_FACE_ID:
                new.append(Rps(data=RpsData()))
            elif i.id == DICE_FACE_ID:
                new.append(Dice(data=DiceData()))
            else:
                new.append(seg.Face(data=seg.FaceData(id=str(i.id))))
        elif isinstance(i, elems.Reaction):
            pass
        elif isinstance(i, elems.Poke):
            new.append(seg.Poke(data=seg.PokeData(id=str(i.id), type=str(i.f7))))
        elif isinstance(i, elems.GreyTips):
            continue
        elif isinstance(i, elems.MarketFace):
            new.append(
                seg.MarketFace(data=seg.MarketFaceData(face_id=str(i.face_id), tab_id=str(i.tab_id), name=i.name))
            )
        elif isinstance(i, elems.File):
            file_id = i.file_id or i.file_uuid or ""
            if event:
                if isinstance(event, GroupMessage):
                    ev = onebot_events.GroupFileUploadEvent(
                        time=event.time,
                        self_id=adp.hiro.client.uin,
                        group_id=event.grp_id,
                        user_id=event.uin,
                        file=FileInfo(
                            id=i.file_id or "", name=i.file_name, size=i.file_size, busid=0, url=i.file_url or ""
                        ),
                    )
                    await adp.adapter.trigger(ev)
                elif isinstance(event, FriendMessage):
                    ev = onebot_events.FriendFileUploadEvent(
                        time=event.timestamp,
                        self_id=adp.hiro.client.uin,
                        user_id=event.from_uin,
                        file=FileInfo(
                            id=i.file_uuid or "",
                            name=i.file_name,
                            size=i.file_size,
                            busid=0,
                            hash=i.file_hash or "",
                            url=i.file_url or "",
                        ),
                    )
                    await adp.adapter.trigger(ev)
            new.append(
                seg.File(
                    data=seg.FileData(
                        file_name=i.file_name,
                        file_hash=i.file_hash or "",
                        file_id=file_id,
                        url=i.file_url or "",
                    )
                )
            )
        elif isinstance(i, elems.MulitMsg):
            new.append(
                seg.Forward(
                    data=seg.ForwardData(
                        id=i.resid or "",
                        content=cast(
                            list[Node],
                            await to_onebot_msg(
                                adp,
                                msg=MsgInfo(
                                    scene_type="user",
                                    scene_id=0,
                                    seq=0,
                                    raw_msg=i.messages,  # type: ignore
                                ),
                            ),
                        ),
                    )
                )
            )
        elif isinstance(i, elems.ForwardNode):
            new.append(
                seg.Node(
                    data=seg.NodeData(
                        content=await to_onebot_msg(
                            adp,
                            msg=MsgInfo(
                                scene_type="user",
                                scene_id=i.sender_uin,
                                seq=0,
                                raw_msg=i.content,  # type: ignore
                            ),
                        ),
                        user_id=str(i.sender_uin),
                        nickname=i.sender_nick,
                    )
                )
            )
        elif isinstance(i, elems.Json):
            new.append(seg.Json(data=JsonData(data=i.raw.decode())))
        else:
            continue
    if len(new) == 0:
        logger.warning(f"Empty message: {msgc}")
    return new


async def to_hiro_msg(
    msg: list[seg.SegmentUnion], hiro_client: Client, target: TargetInfo
) -> list[HiroElement | elems.ForwardNode]:
    new: list[HiroElement | elems.ForwardNode] = []
    for i in msg:
        if isinstance(i, seg.Text):
            new.append(elems.Text(text=i.data.text))
        elif isinstance(i, seg.At):
            if i.data.qq == "all":
                new.append(elems.AtAll(text="@全体成员"))
            else:
                try:
                    qq = int(i.data.qq)
                except ValueError:
                    continue
                try:
                    uid = await info_mgr.uid_mgr.from_uin(qq)
                except ValueError:
                    logger.warning(f"未知 uin {qq},已跳过 at 段")
                    continue
                try:
                    info = await hiro_client.get_user_info(uid)
                except AttributeError:
                    info = await hiro_client.get_user_info(qq)
                new.append(elems.At(text=f"@{info.name}", uin=qq, uid=uid))
        elif isinstance(i, seg.Reply):
            msgid = int(i.data.id)
            msg_info = await info_mgr.msgid_mgr.fetch(msgid)
            new.append(
                elems.Quote(
                    seq=msg_info.seq,
                    uin=msg_info.uin,
                    timestamp=msg_info.timestamp,
                    uid=msg_info.uid,
                    msg=msg_info.text,
                )
            )
        elif isinstance(i, seg.Face):
            faceid = int(i.data.id)
            new.append(elems.Emoji(id=faceid))
        elif isinstance(i, Rps):
            new.append(elems.Emoji(id=RPS_FACE_ID))
        elif isinstance(i, Dice):
            new.append(elems.Emoji(id=DICE_FACE_ID))
        elif isinstance(i, seg.Poke):
            try:
                poke_id = int(i.data.id)
                poke_type = int(i.data.type)
            except ValueError:
                logger.warning(f"无效 poke 段: id={i.data.id!r}, type={i.data.type!r}")
                continue
            new.append(elems.Poke(id=poke_id, f7=poke_type, f8=0))
        elif isinstance(i, seg.MarketFace):
            new.append(
                elems.MarketFace(
                    face_id=i.data.face_id.encode(),
                    name=i.data.name,
                    tab_id=int(i.data.tab_id),
                    width=512,
                    height=512,
                )
            )
        elif isinstance(i, seg.Node):
            new.append(
                elems.ForwardNode(
                    content=await to_hiro_msg(i.data.content, hiro_client, target),  # type: ignore
                    sender_uin=int(i.data.user_id),
                    sender_nick=i.data.nickname,
                )
            )
        elif isinstance(i, seg.Forward):
            if i.data.content:
                content = cast("list[seg.SegmentUnion]", i.data.content)
                new.append(
                    elems.MulitMsg(
                        messages=cast(
                            list[elems.ForwardNode],
                            cast(object, await to_hiro_msg(content, hiro_client, target)),
                        )
                    )
                )
            elif i.data.id:
                new.append(elems.MulitMsg(resid=i.data.id))
            else:
                continue
        elif isinstance(i, seg.Image):
            url = urlparse(i.data.file)
            scheme = url.scheme
            path = unquote(url.path)
            if scheme in ["http", "https"]:
                async with httpx.AsyncClient() as cli:
                    retried = 0
                    response = None
                    while retried < 3:
                        candidate = await cli.get(url.geturl())
                        if candidate.status_code == 200:
                            response = candidate
                            break
                        retried += 1
                    if response is None:
                        continue
                    if target.target == "group":
                        img = await hiro_client.upload_grp_image(
                            grp_id=target.id, is_emoji=i.data.is_emoji, image=io.BytesIO(response.content)
                        )
                    else:
                        img = await hiro_client.upload_friend_image(
                            uid=await info_mgr.uid_mgr.from_uin(target.id),
                            is_emoji=i.data.is_emoji,
                            image=io.BytesIO(response.content),
                        )
            elif scheme == "file":
                with open(path, "rb") as f:
                    if target.target == "group":
                        img = await hiro_client.upload_grp_image(grp_id=target.id, is_emoji=i.data.is_emoji, image=f)
                    else:
                        img = await hiro_client.upload_friend_image(
                            uid=await info_mgr.uid_mgr.from_uin(target.id),
                            is_emoji=i.data.is_emoji,
                            image=f,
                        )
            elif scheme == "base64":
                data = i.data.file.removeprefix("base64://")
                img = base64.b64decode(data)
                if target.target == "group":
                    img = await hiro_client.upload_grp_image(
                        grp_id=target.id,
                        is_emoji=i.data.is_emoji,
                        image=io.BytesIO(img),
                    )
                else:
                    img = await hiro_client.upload_friend_image(
                        uid=await info_mgr.uid_mgr.from_uin(target.id),
                        is_emoji=i.data.is_emoji,
                        image=io.BytesIO(img),
                    )
            else:
                continue
            new.append(img)
        elif isinstance(i, seg.Record):
            url = urlparse(i.data.file)
            scheme = url.scheme
            path = unquote(url.path)
            if scheme in ["http", "https"]:
                async with httpx.AsyncClient() as cli:
                    response = await cli.get(url.geturl())
                    if target.target == "group":
                        voice = await hiro_client.upload_grp_audio(grp_id=target.id, voice=io.BytesIO(response.content))
                    else:
                        voice = await hiro_client.upload_friend_audio(
                            uid=await info_mgr.uid_mgr.from_uin(target.id),
                            voice=io.BytesIO(response.content),
                        )
            elif scheme == "file":
                with open(path, "rb") as f:
                    if target.target == "group":
                        voice = await hiro_client.upload_grp_audio(grp_id=target.id, voice=f)
                    else:
                        voice = await hiro_client.upload_friend_audio(
                            uid=await info_mgr.uid_mgr.from_uin(target.id),
                            voice=f,
                        )
            elif scheme == "base64":
                data = i.data.file.removeprefix("base64://")
                voice = base64.b64decode(data)
                if target.target == "group":
                    voice = await hiro_client.upload_grp_audio(grp_id=target.id, voice=io.BytesIO(voice))
                else:
                    voice = await hiro_client.upload_friend_audio(
                        uid=await info_mgr.uid_mgr.from_uin(target.id), voice=io.BytesIO(voice)
                    )
            else:
                continue
            new.append(voice)

        elif isinstance(i, seg.Video):
            url = urlparse(i.data.file)
            scheme = url.scheme
            path = unquote(url.path)
            if scheme in ["http", "https"]:
                async with httpx.AsyncClient() as cli:
                    response = await cli.get(url.geturl())
                    if response.status_code != 200:
                        continue
                    if target.target == "group":
                        video = await hiro_client.upload_grp_video(io.BytesIO(response.content), target.id)
                    else:
                        video = await hiro_client.upload_friend_video(
                            io.BytesIO(response.content),
                            await info_mgr.uid_mgr.from_uin(target.id),
                        )
            elif scheme == "file":
                with open(path, "rb") as f:
                    if target.target == "group":
                        video = await hiro_client.upload_grp_video(f, target.id)
                    else:
                        video = await hiro_client.upload_friend_video(f, await info_mgr.uid_mgr.from_uin(target.id))
            elif scheme == "base64":
                data = i.data.file.removeprefix("base64://")
                video = base64.b64decode(data)
                if target.target == "group":
                    video = await hiro_client.upload_grp_video(io.BytesIO(video), target.id)
                else:
                    video = await hiro_client.upload_friend_video(
                        io.BytesIO(video), await info_mgr.uid_mgr.from_uin(target.id)
                    )
            else:
                continue
            new.append(video)
        elif isinstance(i, seg.File):
            logger.warning("file 段暂不支持在消息中直接发送,请使用 upload_group_file / upload_private_file")
            continue
        elif isinstance(i, GreyTips):
            new.append(elems.GreyTips(text=i.data.text))
        else:
            continue

    return new
