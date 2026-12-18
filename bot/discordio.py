"""The Discord layer: thin, no decisions. core.py decides; this only talks to discord.py. Run by `factory-bot run`."""

import asyncio
import logging

import core

POLL = 30


def run(cfg):
    import discord  # only the bot's own project has it

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logging.getLogger("discord").setLevel(logging.WARNING)
    intents = discord.Intents.default()
    intents.message_content = True  # replies in item threads (turn it on in the Developer Portal)
    client = discord.Client(intents=intents)
    none = discord.AllowedMentions.none()

    def build_view(spec):
        v = discord.ui.View(timeout=None)
        if spec["select"]:
            opts = [discord.SelectOption(label=label, value=value) for label, value in spec["items"]]
            v.add_item(discord.ui.Select(custom_id=spec["custom_id"], options=opts, disabled=spec["disabled"]))
        else:
            for label, cid in spec["items"]:
                v.add_item(discord.ui.Button(label=label, custom_id=cid, disabled=spec["disabled"]))
        return v

    async def chan(cid):
        return client.get_channel(cid) or await client.fetch_channel(cid)

    class Api:
        async def ensure_category(self, guild, name):
            g = client.get_guild(guild) or await client.fetch_guild(guild)
            for c in await g.fetch_channels():
                if isinstance(c, discord.CategoryChannel) and c.name.lower() == name:
                    return c.id
            return (await g.create_category(name)).id

        async def text_channels(self, guild):
            g = client.get_guild(guild) or await client.fetch_guild(guild)
            return [(c.id, c.name) for c in await g.fetch_channels() if isinstance(c, discord.TextChannel)]

        async def create_channel(self, guild, category, name):
            g = client.get_guild(guild) or await client.fetch_guild(guild)
            return (await g.create_text_channel(name, category=await chan(category))).id

        async def send(self, channel, text, mention=None, view=None):
            allowed = (
                discord.AllowedMentions(users=[discord.Object(mention)], everyone=False, roles=False, replied_user=False)
                if mention
                else none
            )
            kw = {"view": build_view(view)} if view else {}
            m = await (await chan(channel)).send(text, allowed_mentions=allowed, **kw)
            return m.id

        async def pin(self, channel, message):
            await (await (await chan(channel)).fetch_message(message)).pin()

        async def edit(self, channel, message, text):
            try:
                await (await (await chan(channel)).fetch_message(message)).edit(content=text, allowed_mentions=none)
            except discord.NotFound:
                return False
            return True

        async def create_thread(self, channel, name, text):
            t = await (await chan(channel)).create_thread(name=name[:90], type=discord.ChannelType.public_thread)
            await t.send(text, allowed_mentions=none)
            return t.id

        async def post(self, thread, text):
            await (await chan(thread)).send(text, allowed_mentions=none)

        async def post_question(self, thread, text, view):
            await (await chan(thread)).send(text, view=build_view(view), allowed_mentions=none)

        async def ephemeral(self, tap, text):
            await tap.raw.response.send_message(text, ephemeral=True)

        async def show_choice(self, tap, text, view):
            await tap.raw.response.edit_message(content=text, view=build_view(view), allowed_mentions=none)

        async def say(self, msg, text):
            await msg.raw.reply(text, allowed_mentions=none)

        async def react(self, msg):
            try:
                await msg.raw.add_reaction("\u2705")
            except discord.Forbidden:  # the invite link may omit Add Reactions: the answer is saved anyway
                core.log.info("no permission to react")

    api, memo, box, stop = Api(), {}, {"cfg": None}, []

    async def ask_for_permissions(found):
        """Missing a permission the bot needs (e.g. invited before it needed Manage Channels): once per process, post
        the invite link, @mentioning the owner, in the first channel the bot can write to. Clicking it grants the rest."""
        g = client.get_guild(found.guild)
        if g is None or memo.get("perm_asked"):
            return
        need = discord.Permissions(core.REQUIRED)  # only ask the owner for what the bot can't work without
        if need.is_subset(g.me.guild_permissions):
            return
        memo["perm_asked"] = True
        url = core.invite_url(client.application_id)
        for ch in g.text_channels:
            if ch.permissions_for(g.me).send_messages:
                text = (
                    f"<@{found.owner}> The factory bot needs more permissions (it makes each area's channel itself). "
                    f"Open this link, pick this server, Authorize:\n{url}"
                )
                await ch.send(text, allowed_mentions=discord.AllowedMentions(users=[discord.Object(found.owner)]))
                core.log.info("asked the owner for permissions in #%s", ch.name)
                return
        core.log.warning("missing permissions and no channel to say so in: %s", url)

    async def loop():
        await client.wait_until_ready()
        while not client.is_closed():
            try:
                found, why = core.resolve_config(cfg, [(g.id, g.owner_id) for g in client.guilds])
                if why == "many":
                    stop.append("the bot has joined more than one server: one bot app serves one server. Remove it from the others.")
                    await client.close()
                    return
                if why == "none":
                    core.log.info("waiting to be added to your server: %s", core.invite_url(client.application_id))
                else:
                    box["cfg"] = found
                    await ask_for_permissions(found)
                    await core.tick(found, api, memo)
            except Exception as e:  # noqa: BLE001 - keep running; log the type only
                core.log.warning("pass failed: %s", type(e).__name__)
            await asyncio.sleep(POLL)

    @client.event
    async def on_ready():
        core.log.info("connected")

    @client.event
    async def setup_hook():
        client.loop.create_task(loop())

    @client.event
    async def on_message(m):
        parent = getattr(m.channel, "parent_id", None)
        msg = core.Msg(m.id, m.author.id, m.author.bot, m.guild.id if m.guild else None, m.channel.id, parent, m.content, m)
        if box["cfg"]:
            await core.handle(box["cfg"], msg, api)

    @client.event
    async def on_interaction(i):
        # Taps are handled here, not in view callbacks, so buttons keep working after a restart.
        if i.type != discord.InteractionType.component or i.guild is None:
            return
        data = i.data or {}
        tap = core.Tap(
            i.id, i.user.id, i.guild.id, i.channel_id, getattr(i.channel, "parent_id", None),
            data.get("custom_id", ""), tuple(data.get("values", ())), i,
        )  # fmt: skip
        if box["cfg"]:
            await core.handle_tap(box["cfg"], tap, api)

    client.run(cfg.token, log_handler=None)
    if stop:
        raise SystemExit(f"factory-bot: {stop[0]}")
