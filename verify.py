import asyncio,sys,json,tempfile
from pathlib import Path
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client
import guitarpro as gp

def make_fixture(path):
    """Structural test only. No user assets or binary style data."""
    from zipfile import ZipFile
    with ZipFile(path, 'w') as z:
        z.writestr('Content/score.gpif', """<GPIF>
        <GPVersion>8.1.5</GPVersion><Score><Title/><Artist/></Score>
        <MasterTrack><Tracks>0</Tracks><Automations><Automation><Type>Tempo</Type><Value>120 2</Value></Automation></Automations></MasterTrack>
        <Tracks><Track id="0"><Name>Fixture</Name><InstrumentSet><Type>electricGuitar</Type></InstrumentSet><PlaybackState>Default</PlaybackState>
        <RSE><ChannelStrip version="E56"><Parameters>0 0 0 0 0 0 0 0 0 0 0 0.5 0.5 0 0 0</Parameters>
        <Automations><Automation><Type>DSPParam_12</Type><Bar>0</Bar><Position>0</Position><Value>0.5</Value></Automation></Automations>
        </ChannelStrip></RSE><Staves><Staff><Properties>
        <Property name="Tuning"><Pitches>40 45 50 55 59 64</Pitches></Property>
        </Properties></Staff></Staves><Sounds><Sound><Name>Test</Name><Path>Fixture</Path><Role>User</Role>
        <RSE><EffectChain/></RSE></Sound></Sounds></Track></Tracks>
        <MasterBars><MasterBar><Time>4/4</Time><Bars>0</Bars></MasterBar></MasterBars>
        <Bars/><Voices/><Beats/><Notes/><Rhythms/></GPIF>""")


async def test(d):
    log = d / "server.log"
    with log.open("w") as stderr, log.open("r", errors="replace") as diagnostics:
        try:
            await verify(d, stderr, diagnostics)
        except BaseException:
            print(log.read_text(errors="replace"), file=sys.stderr)
            raise


async def verify(d, stderr, diagnostics):
    import os
    fixture = d / 'fixture.gp'
    make_fixture(fixture)
    server=StdioServerParameters(command=sys.executable,env={'GP_MCP_HOME':str(d/'history'),'MPLCONFIGDIR':str(d/'mpl'),**({'COVERAGE_PROCESS_START':os.environ['COVERAGE_PROCESS_START']} if 'COVERAGE_PROCESS_START' in os.environ else {}),'GP8_TEMPLATE':os.getenv('GP8_TEMPLATE',str(fixture))},args=[str(Path.cwd()/'guitar_pro_stdio.py')])
    async with stdio_client(server, errlog=stderr) as (r,w),ClientSession(r,w) as s:
        await s.initialize()
        tools=(await s.list_tools()).tools
        assert len(tools)>=39
        async def call(tool, expected_error=None, **args):
            diagnostics.seek(0, 2)
            res = await s.call_tool(tool, args)
            logs = diagnostics.read()
            message = res.content[0].text
            if res.is_error:
                if not expected_error:
                    raise AssertionError((tool, message))
                # The SDK redacts unexpected exceptions in the MCP response.
                if message == f"Error executing tool {tool}":
                    assert any(line.startswith(expected_error) for line in logs.splitlines()), (tool, expected_error, logs)
                else:
                    assert expected_error in message, (tool, expected_error, message)
                return
            data = json.loads(message)
            if expected_error:
                assert data['status'] == 'error' and expected_error in data['message'], (tool, expected_error, data)
                return
            assert data['status'] == 'success', (tool, data)
            return data.get('data', data)
        from zipfile import ZipFile
        source=d/'rse.gp'
        with ZipFile(source,'w') as z:
            z.writestr('Content/score.gpif','<GPIF><GPVersion>8.1.5</GPVersion><Tracks><Track><Name>Test</Name><InstrumentSet><Type>electricGuitar</Type></InstrumentSet><Sounds><Sound><Name>Lead</Name><MIDI><Program>25</Program></MIDI><RSE><SoundbankPatch>Classic-Guitar</SoundbankPatch><EffectChain/></RSE></Sound></Sounds></Track></Tracks></GPIF>')
            z.writestr('VERSION','test')
        src=os.getenv('TEST_GP8',str(source))
        dest=str(d/'delay.gp')
        await call('set_gp8_guitar_sound',file_path=src,output_path=dest)
        await call('set_gp8_guitar_sound',file_path=src,output_path=dest,expected_error='ValueError: Choose an unused .gp filename')
        info=await call('get_gp8_sounds',file_path=dest)
        assert [x['id'] for x in info[0]['effects']]==['E03_OverdriveScreamer','A06_StackBritishStack','E30_EqGEq','M12_DelayDigitalDelay']
        if 'TEST_GP8' in os.environ:
            assert info==await call('get_gp8_sounds',file_path=src)
        with ZipFile(src) as zin, ZipFile(dest) as zout:
            assert all(zin.read(n)==zout.read(n) for n in zin.namelist() if n!='Content/score.gpif')
        off=await call('set_gp8_guitar_sound',file_path=dest,output_path=str(d/'dry.gp'),preset='keep',delay=False)
        assert off[0]['effects']==info[0]['effects'][:3]
        assert len(tools)==79
        a,b,c=[str(d/f'{x}.gp') for x in 'abc']
        bars=[[{'notes':[{'string':1,'fret':5,'palm_mute':True}]},
               {'notes':[{'string':1,'fret':6,'tapping':True}]},
               {'notes':[{'string':1,'fret':7,'harmonic':'Pinch'}]},
               {'notes':[{'string':1,'fret':8}],'dip':-2}],
              [{'duration':8,'notes':[{'string':2,'fret':5},{'string':1,'fret':5}]},
               {'duration':8},{'duration':4,'notes':[{'string':2,'fret':7,'bend':2}]},
               {'duration':2,'notes':[{'string':2,'fret':9,'vibrato':True}]}]]
        await call('create_gp8_score',output_path=a,bars=bars,title='GP8 Native',tempo=96)
        copy_path = str(d/'copy.gp')
        copied = await call('copy_gp8_sound',file_path=a,donor_path=a,output_path=copy_path,name='Copy')
        assert copied['sound_index'] == 1
        assert (await call("get_measures",source=a))["frames"][0]["notes"][0]["midi"]==69
        await call("suggest_fingering",source=a,apply=True,output_path=str(d/"positions.gp"))
        mult=str(d/"poly.gp")
        await call("write_gp8_bars",file_path=a,output_path=mult,voice=1,bars=[[dict(duration=1,notes=[dict(string=6,fret=0)])]])
        merged=str(d/"merged.gp")
        await call("edit_gp8_timeline",file_path=mult,output_path=merged,action="merge_voices")
        assert len((await call("get_measures",source=merged))["frames"][1]["notes"])==2
        marked=str(d/"marked.gp")
        await call("practice_track",source=a,action="annotate",output_path=marked)
        assert (await call("read_gp8_score",file_path=marked))["beats"][0]["pick"]=="Down"
        compact=str(d/'compact.gp')
        assert (await call('compact_gp8_score',file_path=marked,output_path=compact))['removed']['Note']>0
        assert (await call('read_gp8_score',file_path=compact))['beats']==(await call('read_gp8_score',file_path=marked))['beats']
        capo=str(d/"capo.gp")
        await call("set_capo",source=a,output_path=capo,fret=2)
        assert (await call("get_measures",source=capo))["frames"][0]["notes"][0]["midi"]==71
        assert (await call("score_versions",action="compare",file_path=a,other_path=capo))["diff"]
        await call("practice_track",source=a,action="exercise",count=1,repeats=3,output_path=str(d/"loop.gp"))
        if os.getenv("TEST_ALPHATAB"):
            import subprocess as sp
            wav=str(d/'render.wav')
            await call('export_preview',source=a,output_path=wav)
            await call('export_preview',source=a,output_path=str(d/'tab.pdf'))
            assert (d/'tab.pdf').read_bytes().startswith(b'%PDF')
            analysis=await call('analyze_audio',file_path=wav,bpm=96,first_beat=0)
            assert analysis['bar_seconds'][:2]==[0,2.5]
            from importlib.util import find_spec
            if find_spec('imageio_ffmpeg'):
                mp3=str(d/'render.mp3')
                await call('export_preview',source=a,output_path=mp3)
                await call('analyze_audio',file_path=mp3,bpm=96)
            bg=str(d/'backing.gp')
            await call('add_gp8_backing',file_path=a,audio_path=wav,output_path=bg,
                       bpm=96,bar_seconds=[.2,2.7])
            inspected=json.loads(sp.check_output(['node','src/gp_backend/convert.mjs',bg,'inspect']))
            assert inspected['audio']==Path(wav).stat().st_size and inspected['sync']==[200,2700],inspected
            sync=str(d/'realigned.gp')
            await call('edit_gp8_backing',file_path=bg,action='resync',output_path=sync,bpm=96,offset_seconds=.1)
            assert (await call('edit_gp8_backing',file_path=sync,action='inspect'))['bar_seconds']==[.1,2.6]
            swapped=str(d/'swapped.gp')
            await call('edit_gp8_backing',file_path=sync,action='replace',audio_path=wav,output_path=swapped,bpm=96)
            clean=str(d/'clean.gp')
            await call('edit_gp8_backing',file_path=swapped,action='detach',output_path=clean)
            assert not (await call('read_gp8_score',file_path=clean))['audio_features']
            await call('edit_gp8_timeline',file_path=clean,action='insert',index=1,count=1,output_path=str(d/'long.gp'))
            print('Backing track, sync, preview and analysis OK')
            converted=str(d/"convert.gp")
            await call("convert_to_gp8",file_path=a,output_path=converted)
            assert (await call("get_gp8_project",file_path=converted))["bars"][1]["time"]=="4/4"
        undo=str(d/"undo.gp")
        redo=str(d/"redo.gp")
        await call("score_versions",action="undo",file_path=capo,output_path=undo)
        await call("score_versions",action="redo",file_path=undo,output_path=redo)
        assert Path(undo).read_bytes()==Path(a).read_bytes()
        assert Path(redo).read_bytes()==Path(capo).read_bytes()
        ins=str(d/"insert.gp")
        await call("edit_gp8_timeline",file_path=a,output_path=ins,action="insert",index=1,count=2)
        assert (await call("get_measures",source=ins,count=4))["frames"][-1]["measure"]==3
        restored=str(d/"restore.gp")
        await call("edit_gp8_timeline",file_path=ins,output_path=restored,action="delete",index=1,count=2)
        assert (await call("get_measures",source=a))==(await call("get_measures",source=restored))
        imported=str(d/"donor.gp")
        await call("edit_gp8_timeline",file_path=restored,output_path=imported,action="import_track",donor=a)
        assert (await call("get_measures",source=imported,track_index=1))==(await call("get_measures",source=a))
        multi_xml=str(d/"multi.musicxml")
        await call("export_musicxml",source=imported,track_indices=[0,1],output_path=multi_xml)
        await call("import_musicxml",file_path=multi_xml,part_indices=[0,1])
        assert (await call("get_song_info"))["track_count"]==2
        await call("save_guitar_pro",file_path=str(d/"multi.gp5"))
        automation=str(d/"automation.gp")
        await call("automate_gp8_mix",file_path=a,output_path=automation,points=[dict(bar=0,position=.5,tempo=132,pan=.7,volume=.6)])
        assert (await call("get_gp8_project",file_path=automation))["tempos"][-1]["value"]=="132 2"
        split=str(d/"split.gp")
        await call("arrange_track",action="split",source=a,output_path=split)
        assert (await call("get_measures",source=split,track_index=1))["frames"][0]["notes"][0]["midi"]==69
        assert not (await call("get_measures",source=split))["frames"][0]["notes"]
        eb=str(d/"fixed.gp")
        fixed=dict(mode="preserve_fingering",tuning_high_first=[63,58,54,49,44,39])
        preview=await call("retune_track",source=a,output_path=eb,**fixed)
        assert preview["changes"] and not Path(eb).exists()
        assert all(x["midi"]==x["old_midi"]-1 for x in preview["changes"])
        await call("retune_track",source=a,output_path=eb,apply=True,**fixed)
        original=(await call("read_gp8_score",file_path=a))["beats"]
        shifted_beats=(await call("read_gp8_score",file_path=eb))["beats"]
        for beat in original:
            for note in beat["notes"]:
                note["midi"]-=1
        assert original==shifted_beats
        await call("create_guitar_part",tab="6:0+1:3 5:2",apply=True)
        old_frames=(await call("get_measures"))["frames"]
        await call("retune_track",**fixed)
        assert (await call("get_measures"))["frames"]==old_frames
        await call("retune_track",apply=True,mode="preserve_fingering",tuning_high_first=[64,59,55,50,45,38])
        dropped=str(d/"drop.gp5")
        await call("save_guitar_pro",file_path=dropped)
        await call("load_guitar_pro",file_path=dropped)
        drop=(await call("get_measures"))["frames"]
        def tab_positions(frames):
            return sorted((b['beat'],n['string'],n['fret'],n['midi']) for b in frames for n in b['notes'])
        assert tab_positions(drop)==[(0,1,3,67),(0,6,0,38),(1,5,2,47)]
        await call("retune_track",apply=True,mode="preserve_fingering",tuning_high_first=[64]*5,expected_error='ValueError: Keeping fingering requires the same string count')
        assert (await call("get_measures"))["frames"]==drop
        print("Fixed fingering GP5/GP8 OK")
        tuned=str(d/"seven.gp")
        pitched=str(d/"pitch-harmonic.gp")
        await call("retune_track",source=a,apply=True,output_path=pitched,tuning_high_first=[63,58,54,49,44,39])
        n=(await call("read_gp8_score",file_path=pitched))["beats"][2]["notes"][0]
        assert n["midi"]==71 and n["effects"]["HarmonicType"]=="Pinch"
        natural=str(d/"natural.gp")
        await call("create_gp8_score",output_path=natural,bars=[[dict(duration=1,notes=[dict(string=1,fret=12,harmonic="Natural")])]])
        await call("retune_track",source=natural,expected_error='ValueError: Keep tuning on strings with natural harmonics',apply=True,output_path=tuned,tuning_high_first=[63,58,54,49,44,39])
        assert not Path(tuned).exists()
        await call("retune_track",source=natural,tuning_high_first=[64,59,55,50,45,38])
        plain=str(d/"plain.gp")
        await call("create_gp8_score",output_path=plain,bars=[[dict(duration=1,notes=[dict(string=1,fret=5)])]])
        await call("retune_track",source=plain,apply=True,output_path=tuned,tuning_high_first=[63,58,54,49,44,39,34])
        ret=await call("get_measures",source=tuned)
        assert len(ret["tuning"])==7 and ret["frames"][0]["notes"][0]["midi"]==69
        xml=str(d/"native.musicxml")
        await call("export_musicxml",source=tuned,output_path=xml)
        await call("import_musicxml",file_path=xml)
        assert (await call("get_measures"))["frames"]==ret["frames"]
        await call('create_gp8_score',output_path=a,bars=bars,expected_error=f"FileExistsError: {a}")
        # Native RSE tools use the same temporary template as the notation tests.
        def gpfile(name):
            return str(d/(name+'.gp'))
        ids={item['id']:item for item in await call('list_gp8_effects',file_path=a)}
        assert ids['A06_StackBritishStack']['counts']==[8] and ids['A07_StackRecti']['amp']
        chain=[dict(id='E03_OverdriveScreamer',parameters=[.75,.3,.6]),
               dict(id='A06_StackBritishStack',parameters=[1,.7,.5,.4,.5,.4,.7,0]),
               dict(id='M12_DelayDigitalDelay',parameters=[.25,.3,.15]),
               dict(id='M04_StudioReverbRoomAmbience',parameters=[1,.3,.4,.5,.2])]
        for invalid, reason in [
            (chain*2, 'ValueError: Maximum six effect slots'),
            ([dict(id='bogus',parameters=[1])], 'ValueError: Unknown effect or incorrect parameter count for bogus'),
            ([dict(id='M12_DelayDigitalDelay',parameters=[.1,.2])], 'ValueError: Unknown effect or incorrect parameter count for M12_DelayDigitalDelay'),
        ]:
            await call('set_gp8_effect_chain',file_path=a,output_path=gpfile('chain'),effects=invalid,expected_error=reason)
            assert not Path(gpfile('chain')).exists()
        await call('set_gp8_effect_chain',file_path=a,output_path=gpfile('chain'),effects=chain)
        donor = gpfile('library')
        with ZipFile(gpfile('chain')) as source_archive, ZipFile(donor,'w') as dest_archive:
            for item in source_archive.namelist():
                payload=source_archive.read(item)
                if item=='Content/score.gpif':
                    payload=payload.replace(b'M12_DelayDigitalDelay', b'Fixture_Delay')
                dest_archive.writestr(item,payload)
        extra=await call('list_gp8_effects',donor_paths=[donor],query='Fixture_Delay')
        assert len(extra)==1 and not extra[0]['builtin'] and extra[0]['counts']==[3]
        await call('set_gp8_effect_chain',file_path=a,output_path=gpfile('external'),
                   effects=[dict(id='Fixture_Delay',parameters=[.5,.1,.2])],donor_paths=[donor])
        assert (await call('get_gp8_effect_chain',file_path=gpfile('external')))['effects'][0]['id']=='Fixture_Delay'
        assert 'sound' in (await call('score_versions',action='compare',file_path=a,other_path=gpfile('external')))['changed']
        slots=await call("import_gp8_effects",file_path=a,donor_paths=[gpfile("chain")])
        assert slots[0]["id"]==chain[0]["id"]
        await call('set_gp8_amp',file_path=gpfile('chain'),output_path=gpfile('amp'),
                   amp_id='A07_StackRecti',parameters=[.6,.5,.5,.5,.5,.5,.5])
        assert ids['A06_StackBritishStack']['controls']['gain']==1
        assert ids['A05_StackBritishVintage']['controls']['gain']==0
        assert ids['A08_StackModern']['channels']['crunch']==.5
        assert ids['E30_EqGEq']['controls']['hz_1600']==4
        for invalid_controls, reason in [
            ({'gain':1.2}, 'controls.gain\n  Input should be less than or equal to 1'),
            ({'bad':.1}, 'ValueError: Unknown control bad'),
            ({'mid':.2,'3':.3}, 'ValueError: Invalid or repeated parameter 3'),
            ({'channel':.4}, 'ValueError: Expected channel value'),
            ({}, 'ValueError: Supply at least one control'),
        ]:
            await call('set_gp8_amp',file_path=gpfile('chain'),output_path=gpfile('named'),
                       controls=invalid_controls,expected_error=reason)
            assert not Path(gpfile('named')).exists()
        await call('set_gp8_amp',file_path=gpfile('chain'),output_path=gpfile('named'),
                   controls={'Gain':.72,'bass':.42,'middle':.63,'treble':.55,'presence':.44})
        named=await call('get_gp8_effect_chain',file_path=gpfile('named'))
        assert named['effects'][1]['parameters']==[1,.72,.42,.63,.55,.44,.7,0]
        assert named['effects'][1]['controls']['gain']==.72
        await call('set_gp8_effect_parameters',file_path=gpfile('named'),output_path=gpfile('digital'),
                   effect_index=2,parameters={'time':.27,'feedback':.33,'mix':.16})
        digital=await call('get_gp8_effect_chain',file_path=gpfile('digital'))
        assert digital['effects'][2]['parameters']==[.27,.33,.16]
        assert digital['effects'][1]==named['effects'][1]
        await call('set_gp8_amp',file_path=gpfile('amp'),output_path=gpfile('recti'),
                   controls={'channel':1,'middle':.74,'master':.64})
        recti=(await call('get_gp8_effect_chain',file_path=gpfile('recti')))['effects'][1]
        assert recti['id']=='A07_StackRecti' and recti['parameters']==[1,.5,.5,.74,.5,.5,.64]
        assert recti['controls']['mid']==.74
        print('Named RSE controls OK')
        await call('set_gp8_effect_parameters',file_path=gpfile('amp'),output_path=gpfile('patch'),
                   effect_index=2,parameters={'2':1.1},expected_error='parameters.2\n  Input should be less than or equal to 1')
        await call('set_gp8_effect_parameters',file_path=gpfile('amp'),output_path=gpfile('patch'),
                   effect_index=2,parameters={'2':.23},bypass=True)
        patched=await call('get_gp8_effect_chain',file_path=gpfile('patch'))
        assert patched['effects'][1]['id']=='A07_StackRecti'
        assert patched['effects'][2]['parameters']==[.25,.3,.23] and patched['effects'][2]['bypass']
        preset=str(d/'lead.json')
        await call('save_gp8_preset',file_path=gpfile('patch'),preset_path=preset)
        await call('save_gp8_preset',file_path=gpfile('patch'),preset_path=preset,expected_error=f"FileExistsError: {preset}")
        lead=await call('load_gp8_preset',file_path=gpfile('chain'),output_path=gpfile('lead'),
                        preset_path=preset,new_sound_name='Solo')
        idx=lead['sound_index']
        await call('set_gp8_mixer',file_path=gpfile('lead'),output_path=gpfile('mixed'),
                   volume=.63,pan=.4,state='Solo')
        await call('set_gp8_sound_automation',file_path=gpfile('mixed'),output_path=gpfile('switched'),
                   changes=[dict(bar=2,sound_index=idx)],expected_error='ValueError: Invalid bar index 2')
        await call('set_gp8_sound_automation',file_path=gpfile('mixed'),output_path=gpfile('switched'),
                   changes=[dict(bar=1,sound_index=idx),dict(bar=0,sound_index=0)])
        result=await call('get_gp8_effect_chain',file_path=gpfile('switched'),sound_index=idx)
        assert result['mixer']==dict(volume=.63,pan=.4,state='Solo')
        with ZipFile(gpfile('switched')) as archive:
            xml=archive.read('Content/score.gpif')
            assert b'<Name><![CDATA[Solo]]></Name>' in xml
            assert b'<Label><![CDATA[Solo]]></Label>' in xml
            assert b';Solo;User]]></Value>' in xml
        assert result['effects']==patched['effects']
        assert [ev['bar'] for ev in result['automation']]==[0,1]
        assert result['automation'][1]['sound'].endswith(';Solo;User')
        assert (await call('get_gp8_effect_chain',file_path=gpfile('switched')))['effects'][1]['id']=='A06_StackBritishStack'
        assert (await call('read_gp8_score',file_path=gpfile('switched')))==(await call('read_gp8_score',file_path=a))
        print('RSE engine OK')
        project=str(d/'project.gp')
        solo=str(d/'solo.gp')
        before=await call('read_gp8_score',file_path=a)
        await call('edit_gp8_project',file_path=a,output_path=project,bars=[dict(index=0,time=[3,4])],expected_error='ValueError: Change meter on empty bars only')
        assert not Path(project).exists()
        await call('edit_gp8_project',file_path=a,output_path=project,metadata=dict(album='Demo'),
                   tracks=[dict(index=0,add=True,name='Solo',tuning_high_first=[63,58,54,49,44,39])],
                   append_bars=1,bars=[dict(index=2,time=[3,4],section='Lead',tempo=132,accidentals=-1)])
        summary=await call('get_gp8_project',file_path=project)
        assert summary['metadata']['album']=='Demo' and summary['tracks'][1]['name']=='Solo'
        assert summary['bars'][2]==dict(time='3/4',section='Lead')
        assert [a['value'] for a in summary['tempos']]==['96 2','132 2']
        assert (await call('read_gp8_score',file_path=project))['beats']==before['beats']
        assert (await call('read_gp8_score',file_path=project,track_index=1))['beats']==[]
        await call('write_gp8_bars',file_path=project,output_path=solo,track_index=1,start=2,
                   bars=[[dict(duration=2,dotted=True,notes=[dict(string=1,fret=6)])]])
        shifted=str(d/'shifted.gp')
        await call('edit_gp8_project',file_path=solo,output_path=shifted,
                   tracks=[dict(index=1,transpose=1,tuning_high_first=[64,59,55,50,45,40])])
        assert (await call('read_gp8_score',file_path=shifted,track_index=1))['beats'][0]['notes'][0]['midi']==71
        assert (await call('read_gp8_score',file_path=shifted))['beats']==before['beats']
        assert (await call('read_gp8_score',file_path=a))==before
        if os.getenv('TEST_ALPHATAB'):
            import mido
            multi=d/'multi.mid'
            await call('export_gp_to_midi',file_path=shifted,output_path=str(multi))
            mid=mido.MidiFile(multi)
            assert any(m.type=='note_on' and m.note==71 and m.velocity for m in mid.tracks[1])
            assert any(m.type=='set_tempo' and round(mido.tempo2bpm(m.tempo))==132 for m in mid)
        print('GP8 project OK')
        technique=str(d/'technique.gp')
        def note(**kw):
            return dict(string=1,fret=5,**kw)
        triplet=dict(duration=8,tuplet=dict(num=3,den=2),notes=[note()])
        parts=[
            [dict(grace='BeforeBeat',duration=16,notes=[note(legato=True)]),
             dict(**triplet,pick='Down'),dict(**triplet,pick='Up'),triplet,
             dict(notes=[note(bend_curve=dict(start=2,middle=2,end=0,offset1=20,offset2=50))]),
             dict(whammy=dict(middle=-3,end=-6),notes=[note()]),
             dict(notes=[note(tie='start')])],
            [dict(notes=[note(tie='end')]),dict(notes=[note(trill_fret=7)]),
             dict(notes=[note(vibrato='Wide')],tremolo_picking=16),
             dict(brush='Down',notes=[note(),dict(string=2,fret=5)])]]
        for bad, reason in [
            (dict(notes=[note(tie='start')]), 'ValueError: Tie crosses an empty measure'),
            (dict(notes=[note(tie='end')]), 'ValueError: Unmatched tie in measure 0'),
            (dict(notes=[note(bend_curve=dict(middle=1,offset1=90,offset2=30))]), 'ValueError: Reversed curve offsets'),
            (dict(notes=[note()],grace='OnBeat'), 'ValueError: Grace beat needs a following principal beat'),
        ]:
            await call('write_gp8_bars',file_path=project,output_path=technique,track_index=1,
                       bars=[[dict(duration=1,**bad)]],expected_error=reason)
            assert not Path(technique).exists()
        await call('write_gp8_bars',file_path=project,output_path=technique,track_index=1,bars=parts)
        seq=(await call('read_gp8_score',file_path=technique,track_index=1))['beats']
        assert seq[0]['grace']=='BeforeBeat' and seq[1]['tuplet']=={'num':'3','den':'2'}
        assert [b['pick'] for b in seq[1:3]]==['Down','Up']
        assert float(seq[4]['notes'][0]['effects']['BendOriginValue'])==100
        assert float(seq[5]['whammy']['destinationValue'])==-300
        assert seq[6]['notes'][0]['tie']['origin']=='true' and seq[7]['notes'][0]['tie']['destination']=='true'
        assert seq[8]['notes'][0]['marks']['Trill']=='70'
        assert seq[9]['tremolo']=='1/4' and seq[9]['notes'][0]['marks']['Vibrato']=='Wide'
        assert seq[10]['brush']=='Down'
        assert (await call('read_gp8_score',file_path=technique))['beats']==before['beats']
        if os.getenv('TEST_ALPHATAB'):
            import subprocess
            await call('export_gp_to_midi',file_path=technique,output_path=str(d/'tech.mid'))
        variants=str(d/'variants.gp')
        kinds=['Natural','Artificial','Pinch','Tap','Semi']
        slides=['into_below','into_above','out_down','out_up','pick_down','pick_up','shift','legato']
        techniques=[dict(duration=16,notes=[dict(string=1,fret=12,harmonic=h)]) for h in kinds]
        techniques.extend(dict(duration=16,notes=[note(slide=k)]) for k in slides)
        techniques.extend([dict(duration=16,notes=[note(palm_mute=True)]),
                           dict(duration=16,notes=[note(tapping=True)]),
                           dict(duration=16,notes=[note(bend_curve=dict(middle=2,end=0))])])
        await call('create_gp8_score',output_path=variants,bars=[techniques])
        variant_beats=(await call('read_gp8_score',file_path=variants))['beats']
        assert [b['notes'][0]['effects']['HarmonicType'] for b in variant_beats[:5]]==kinds
        if os.getenv('TEST_ALPHATAB'):
            subprocess.run(['node','tests/check_gp8.cjs',technique,variants],check=True)
        print('GP8 techniques OK')
        if os.getenv("TEST_ALPHATAB"):
            import mido
            midi = d / "export.mid"
            await call("export_gp_to_midi",file_path=a,output_path=str(midi))
            assert any(m.type=="note_on" and m.velocity for m in mido.MidiFile(midi))
            print("alphaTab MIDI OK")
        await call("export_gp_to_midi",file_path=a,output_path=a,expected_error='ValueError: Expected .gp input and .mid or .midi output')
        audio=d/"audio.gp"
        import shutil
        shutil.copyfile(a,audio)
        with ZipFile(audio,"a") as z:
            z.writestr("Content/Audio/test.wav",b"fixture")
        assert "backing audio" in (await call("read_gp8_score",file_path=str(audio)))["audio_features"]
        safe=str(d/"safe.gp")
        await call("write_gp8_bars",file_path=str(audio),output_path=safe,bars=bars,expected_error="ValueError: Check ['backing audio'] before replacing beats")
        assert not Path(safe).exists()
        await call("write_gp8_bars",file_path=str(audio),output_path=safe,bars=bars,allow_lossy=True)
        with ZipFile(safe) as z:
            assert z.read("Content/Audio/test.wav")==b"fixture"
        result=await call('read_gp8_score',file_path=a)
        assert result['measures']==2 and len(result['beats'])==8 and result['beats'][5]['notes']==[]
        assert result['beats'][3]['whammy']['middleValue']=='-100.0'
        await call('edit_gp8_notes',file_path=a,output_path=b,changes=[dict(measure=0,beat=0,string=1,fret=3)])
        x=await call('read_gp8_score',file_path=b)
        assert x['beats'][0]['notes'][0]['fret']==3 and x['beats'][0]['notes'][0]['effects']['PalmMuted']
        await call('write_gp8_bars',file_path=b,output_path=c,start=1,bars=[[{'duration':4}]],expected_error='ValueError: Measure 1: expected 1, got 1/4')
        await call('write_gp8_bars',file_path=b,output_path=c,start=1,bars=[bars[1]])
        assert await call('read_gp8_score',file_path=c)==x
        assert await call('get_gp8_sounds',file_path=a)==await call('get_gp8_sounds',file_path=c)
        await call('save_guitar_pro',file_path=str(d/'invalid.gp'),expected_error='Use .gp3/.gp4/.gp5 here')
        assert not (d/'invalid.gp').exists()
        if os.getenv('NATIVE_CHECK'):
            ref=os.environ['NATIVE_CHECK']
            await call('edit_gp8_notes',file_path=ref,output_path=str(d/'shared.gp'),track_index=1,changes=[dict(measure=1,beat=1,string=1,fret=8)])
            seq=await call('read_gp8_score',file_path=str(d/'shared.gp'),track_index=1,start=1)
            assert [i['notes'][0]['fret'] for i in seq['beats'][:3]]==[5,8,5]
        print('Native GP8 OK')
        print('GP8 RSE OK')
        await call('create_new_gp_song',title='GP test')
        tracks=await call('get_gp_tracks')
        assert len(tracks)==1 and tracks[0]['strings']==6
        await call('add_gp_measure')
        await call('add_gp_track',name='Solo')
        await call('set_gp_tuning',track_index=1,pitches=[63,58,54,49,44,39])
        await call('add_gp_note',track_index=0,measure_index=0,string=1,fret=3,duration=1,effects={'vibrato':True})
        fx=[dict(harmonic=dict(kind=k,**extra)) for k,extra in [('natural',{}),('artificial',dict(pitch=9)),('pinch',{}),('tapped',dict(fret=17)),('semi',{})]]
        fx += [dict(palm_mute=True),dict(tapping=True),dict(legato=True),dict(slides=['legatoSlideTo']),dict(grace_fret=2),dict(trill_fret=7),dict(tremolo_picking=16),dict(ghost=True),dict(accent=True),dict(staccato=True),dict(let_ring=True)]
        for k in ['dip','dive','return_','releaseUp','releaseDown','invertedDip','bend','bendRelease','bendReleaseBend','prebend','prebendRelease']:
            key='bend' if k.lower().startswith(('bend','prebend')) else 'tremolo_bar'
            fx.append({key:dict(kind=k,points=[dict(position=0,semitones=0),dict(position=12,semitones=2 if key=='bend' else -2)])})
        events=[dict(measure_index=i//16,beat_index=i%16,string=1,fret=5,duration=16,effects=f) for i,f in enumerate(fx)]
        await call('add_gp_notes',track_index=1,events=events+[events[0]],expected_error=f"ValueError: Event {len(events)}: String already occupied")
        assert not await call('get_track_notes',track_index=1)
        await call('add_gp_notes',track_index=1,events=events+[dict(measure_index=1,beat_index=11,kind='rest',duration=16),dict(measure_index=1,beat_index=12,kind='dead',string=2,fret=3,duration=4)])
        await call('add_gp_notes',track_index=1,events=[dict(measure_index=1,beat_index=13,kind='rest')],expected_error='ValueError: Event 0: Measure overflow')
        a,b,j=[str(d/name) for name in ('test.gp5','again.gp5','score.json')]
        await call('save_guitar_pro',file_path=a)
        await call('load_guitar_pro',file_path=a)
        notes=await call('get_track_notes',track_index=1)
        assert len(notes)==29 and notes[-2]['is_rest'] and notes[-1]['kind']=='dead'
        await call('export_to_json',file_path=j)
        raw=json.loads(Path(j).read_text())
        raw['song']['title']='Edited'
        Path(j).write_text(json.dumps(raw))
        await call('import_from_json',file_path=j)
        await call('save_guitar_pro',file_path=b)
        await call('load_guitar_pro',file_path=b)
        assert notes==await call('get_track_notes',track_index=1)
        song=gp.parse(b)
        assert song.title=='Edited' and len(song.measureHeaders)==2
        assert [t.channel.instrument for t in song.tracks]==[25,24]
        assert [len(t.strings) for t in song.tracks]==[6,6]
        assert song.tracks[1].strings[0].value==63
        assert song.tracks[0].measures[0].voices[0].beats[0].notes[0].effect.vibrato
        beats=[b for bar in song.tracks[1].measures for b in bar.voices[0].beats]
        es=[b.notes[0].effect for b in beats[:27]]
        assert [type(e.harmonic).__name__ for e in es[:5]]==['NaturalHarmonic','ArtificialHarmonic','PinchHarmonic','TappedHarmonic','SemiHarmonic']
        assert es[1].harmonic.pitch.value==9 and es[3].harmonic.fret==17
        assert es[5].palmMute and beats[6].effect.slapEffect.name=='tapping' and es[7].hammer
        assert es[8].slides and es[9].grace and es[10].trill and es[11].tremoloPicking
        assert es[12].ghostNote and es[13].accentuatedNote and es[14].staccato and es[15].letRing
        for i in range(16,27):
            curve=beats[i].effect.tremoloBar if i<22 else es[i].bend
            spec=next(iter(fx[i].values()))
            assert curve.type.name==spec['kind'] and curve.points[-1].value==2*spec['points'][-1]['semitones']
        from importlib.util import find_spec
        if find_spec('music21'):
            part=await call('create_guitar_part',chords=['C','F','G','C'],duration=4,apply=True)
            await call('save_guitar_pro',file_path=str(d/'harmony.gp5'))
            await call('load_guitar_pro',file_path=str(d/'harmony.gp5'))
            legacy=await call('analyze_harmony',engine='music21')
            harmony_bars=[[dict(duration=4,notes=[dict(string=st,fret=f) for st,f in shape])
                           for shape in part['events']]]
            native_path=str(d/'harmony.gp')
            await call('create_gp8_score',output_path=native_path,bars=harmony_bars)
            native=await call('analyze_harmony',engine='music21',source=native_path)
            assert native==legacy and native['key']['name']=='C major'
            assert native['bars'][0]['beats']==['C','F','G','C']
            assert native['bars'][0]['chord'] is None
            print('music21 GP5/GP8 OK')
        print('GP upgrade OK: 79 tools, 2 tracks, 27 legacy effects, GP5/JSON, validation')
with tempfile.TemporaryDirectory() as tmp:
    asyncio.run(asyncio.wait_for(test(Path(tmp)),60))
