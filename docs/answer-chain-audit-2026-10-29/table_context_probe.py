import sys, asyncio, tempfile, json
from pathlib import Path
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from agents.qa.nodes import _tool_to_structured
from xiaowo_web.auth.models import Principal
from xiaowo_web.chat.models import AnswerBundle
from xiaowo_web.chat.manager import ChatManager
from xiaowo_web.storage import WebStore
from tests.web.helpers import make_settings

async def main():
    tables=_tool_to_structured([{'tool':'get_my_program','status':'done','result':{'courses':[{'code':f'T{i:03}','name':f'合成课程{i}','required':True,'credit':2,'term':'2秋'} for i in range(100)]}}])
    class RecordingRunner:
        def __init__(self): self.requests=[]
        async def run(self,request):
            self.requests.append(request)
            if len(self.requests)==1:
                request.emit_table(tables[0])
                return AnswerBundle(markdown='已读取方案，详见下方课程清单。',structured=tables,terminal_reason='local_answer')
            return AnswerBundle(markdown='第二轮合成回答',terminal_reason='local_answer')
    with tempfile.TemporaryDirectory(prefix='xiaowa-table-audit-') as temp:
        settings=make_settings(Path(temp));store=WebStore(settings);store.initialize();runner=RecordingRunner();manager=ChatManager(settings,store,runner)
        principal=Principal('synthetic','cas',{},False,'synthetic-session')
        first=await manager.create_run(principal=principal,question='我的方案需要多少必修课？',mode='local',conversation_id=None)
        await asyncio.gather(*list(manager._tasks.values()))
        conv=store.get_conversation(first['conversation_id'],principal.history_owner_key)
        second=await manager.create_run(principal=principal,question='第二门课怎么样？',mode='local',conversation_id=first['conversation_id'])
        await asyncio.gather(*list(manager._tasks.values()))
        print(json.dumps({'table_row_count':len(tables[0]['rows']),'question_projection_supported':False,'history_message_count':len(conv['messages']),'assistant_metadata_keys':list(conv['messages'][-1]['metadata']),'next_turn_history':runner.requests[1].chat_history,'next_turn_has_second_course': '合成课程1' in json.dumps(runner.requests[1].chat_history,ensure_ascii=False)},ensure_ascii=False,indent=2))
asyncio.run(main())
