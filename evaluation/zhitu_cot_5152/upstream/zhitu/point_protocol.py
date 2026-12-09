"""Qwen GUI final-point scoring; explicit units and no implicit zero fallback."""
import ast,re
PROTOCOL_VERSION="qwen_gui_point_v2"

def parse_point(response):
 text=response.rsplit('</think>',1)[-1]
 tagged=re.findall(r'<answer>\s*([\s\S]*?)\s*</answer>',text,re.I)
 if tagged:text=tagged[-1]
 calls=re.findall(r'(?:pyautogui\.)?(?:click|moveTo)\s*\(([^()]*)\)',text)
 if not calls:return None
 points=[]
 for args in calls:
  try:
   node=ast.parse('f('+args+')',mode='eval').body
   if node.args:
    if len(node.args)!=2 or node.keywords:continue
    x,y=[ast.literal_eval(a) for a in node.args]
   else:
    kw={a.arg:ast.literal_eval(a.value) for a in node.keywords}
    if set(kw)!={'x','y'}:continue
    x,y=kw['x'],kw['y']
   if isinstance(x,bool) or isinstance(y,bool) or not isinstance(x,(int,float)) or not isinstance(y,(int,float)):continue
   if (x,y)==(-1,-1) or (0<=x<=1000 and 0<=y<=1000):points.append((float(x),float(y)))
  except (SyntaxError,ValueError,TypeError):continue
 if not points or len(set(points))!=1:return None
 return points[0]

def point_on_segment(x,y,ax,ay,bx,by):
 return abs((bx-ax)*(y-ay)-(by-ay)*(x-ax))<1e-7 and min(ax,bx)-1e-7<=x<=max(ax,bx)+1e-7 and min(ay,by)-1e-7<=y<=max(ay,by)+1e-7

def geometry(point,region,size):
 if point is None:return False
 refusal=all(v==0 for v in region)
 if refusal:return point==(-1.,-1.)
 if point[0]<0 or point[1]<0:return False
 x,y=point[0]*size[0]/1000,point[1]*size[1]/1000
 if len(region)==4:
  a,b,w,h=region;return a<=x<=a+w and b<=y<=b+h
 assert len(region)>=6 and len(region)%2==0
 inside=False;poly=list(zip(region[::2],region[1::2]))
 for (ax,ay),(bx,by) in zip(poly,poly[1:]+poly[:1]):
  if point_on_segment(x,y,ax,ay,bx,by):return True
  if (ay>y)!=(by>y) and x<(bx-ax)*(y-ay)/(by-ay)+ax:inside=not inside
 return inside

def score_response(response,region,image_size,finish_reason='stop',enable_thinking=False,coordinate_units='normalized_1000'):
 if coordinate_units!='normalized_1000':raise ValueError('This declared Qwen3.5 protocol requires normalized0–1000; do not guess coordinate units.')
 if len(image_size)!=2 or min(image_size)<=0:raise ValueError('Original image dimensions are required.')
 if len(region)!=4 and (len(region)<6 or len(region)%2):raise ValueError('Expected original xywh rectangle, polygon vertices, or allzero refusal annotation.')
 point=parse_point(response);valid=point is not None
 if finish_reason=='length' and enable_thinking and '</think>' not in response and not re.search(r'<answer>[\s\S]*?</answer>',response,re.I):valid=False
 return {'protocol':PROTOCOL_VERSION,'point':point,'format_error':point is None,'valid_final_answer':valid,'length_limited':finish_reason=='length','correct':bool(valid and geometry(point,region,image_size))}
