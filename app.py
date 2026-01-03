from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
from blind_watermark import WaterMark
import os
import threading
import time
from PIL import Image
from PIL.PngImagePlugin import PngInfo
import uuid
import json

app = Flask(__name__)
CORS(app)

# 创建必要的文件夹
UPLOAD_FOLDER = 'uploads'
OUTPUT_FOLDER = 'output'
INFO_FILE = 'watermark_info.json'
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(OUTPUT_FOLDER, exist_ok=True)

# 加载水印信息
def load_watermark_info():
    if os.path.exists(INFO_FILE):
        try:
            with open(INFO_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except:
            return {}
    return {}

# 保存水印信息
def save_watermark_info(info):
    with open(INFO_FILE, 'w', encoding='utf-8') as f:
        json.dump(info, f, ensure_ascii=False, indent=2)

# 将水印信息写入图片元数据
def embed_metadata(image_path, wm_type, wm_param):
    """将水印信息嵌入PNG的元数据中"""
    img = Image.open(image_path)
    metadata = PngInfo()
    metadata.add_text("WatermarkType", wm_type)
    metadata.add_text("WatermarkParam", str(wm_param))
    
    # 重新保存图片并嵌入元数据
    img.save(image_path, pnginfo=metadata)

# 从图片元数据读取水印信息
def extract_metadata(image_path):
    """从PNG的元数据中提取水印信息"""
    try:
        img = Image.open(image_path)
        if hasattr(img, 'text'):
            wm_type = img.text.get("WatermarkType")
            wm_param = img.text.get("WatermarkParam")
            if wm_type and wm_param:
                # 解析参数
                if wm_type == 'text':
                    return {'type': 'text', 'wm_length': int(wm_param)}
                elif wm_type == 'image':
                    # 格式: "64,64"
                    size = tuple(map(int, wm_param.split(',')))
                    return {'type': 'image', 'wm_shape': size}
    except Exception as e:
        print(f"读取元数据失败: {e}")
    return None

def cleanup_old_files():
    """清理超过5分钟的文件"""
    while True:
        try:
            current_time = time.time()
            files_to_delete = []
            
            # 检查uploads文件夹
            if os.path.exists(UPLOAD_FOLDER):
                for filename in os.listdir(UPLOAD_FOLDER):
                    file_path = os.path.join(UPLOAD_FOLDER, filename)
                    if os.path.isfile(file_path):
                        file_time = os.path.getctime(file_path)
                        if current_time - file_time > 300:  # 5分钟 = 300秒
                            files_to_delete.append(file_path)
            
            # 检查output文件夹
            if os.path.exists(OUTPUT_FOLDER):
                for filename in os.listdir(OUTPUT_FOLDER):
                    file_path = os.path.join(OUTPUT_FOLDER, filename)
                    if os.path.isfile(file_path):
                        file_time = os.path.getctime(file_path)
                        if current_time - file_time > 300:  # 5分钟 = 300秒
                            files_to_delete.append(file_path)
            
            # 删除文件
            for file_path in files_to_delete:
                try:
                    os.remove(file_path)
                    print(f"✓ 自动删除过期文件: {file_path}")
                except Exception as e:
                    print(f"✗ 删除文件失败 {file_path}: {e}")
            
        except Exception as e:
            print(f"清理任务出错: {e}")
        
        # 每1分钟检查一次
        time.sleep(60)

def cleanup_file_immediately(file_path):
    """立即清理指定文件"""
    try:
        if os.path.exists(file_path):
            os.remove(file_path)
    except Exception as e:
        print(f"删除文件失败 {file_path}: {e}")

# 存储水印信息的字典
watermark_info = load_watermark_info()

# 启动后台清理线程
cleanup_thread = threading.Thread(target=cleanup_old_files, daemon=True)
cleanup_thread.start()


@app.route('/')
def index():
    return send_from_directory('.', 'index.html')


@app.route('/embed/text', methods=['POST'])
def embed_text():
    """嵌入文字水印"""
    try:
        text = request.form.get('text')
        image_file = request.files.get('image')
        
        if not text or not image_file:
            return jsonify({'success': False, 'error': '缺少必要参数'})
        
        # 保存上传的图片
        input_path = os.path.join(UPLOAD_FOLDER, f'{uuid.uuid4()}.png')
        image_file.save(input_path)
        
        # 生成输出文件名
        output_filename = f'embedded_text_{uuid.uuid4()}.png'
        output_path = os.path.join(OUTPUT_FOLDER, output_filename)
        
        # 嵌入文字水印
        bwm = WaterMark(password_img=1, password_wm=1)
        bwm.read_img(input_path)
        bwm.read_wm(text, mode='str')
        bwm.embed(output_path)
        
        # 保存水印长度信息
        wm_length = len(bwm.wm_bit)
        watermark_info[output_filename] = {
            'type': 'text',
            'wm_length': wm_length
        }
        save_watermark_info(watermark_info)
        
        # 释放 WaterMark 对象以解除文件占用
        del bwm
        
        # 将水印信息写入图片元数据
        embed_metadata(output_path, 'text', wm_length)
        
        # 清理临时文件
        cleanup_file_immediately(input_path)
        
        return jsonify({
            'success': True,
            'output_path': f'/output/{output_filename}',
            'wm_length': wm_length
        })
        
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})


@app.route('/embed/image', methods=['POST'])
def embed_image():
    """嵌入图片水印"""
    try:
        watermark_file = request.files.get('watermark')
        original_file = request.files.get('original')
        
        if not watermark_file or not original_file:
            return jsonify({'success': False, 'error': '缺少必要参数'})
        
        # 保存上传的图片
        watermark_path = os.path.join(UPLOAD_FOLDER, f'wm_{uuid.uuid4()}.png')
        original_path = os.path.join(UPLOAD_FOLDER, f'orig_{uuid.uuid4()}.png')
        
        watermark_file.save(watermark_path)
        original_file.save(original_path)
        
        # 获取原图和水印图片信息
        wm_img = Image.open(watermark_path)
        orig_img = Image.open(original_path)
        orig_width, orig_height = orig_img.size
        
        print(f"原图尺寸: {orig_width}x{orig_height}")
        print(f"水印图片原始尺寸: {wm_img.size}")
        
        # 计算原图能容纳的最大水印尺寸
        orig_capacity_kb = (orig_width * orig_height * 0.036)
        print(f"原图预计容量: {orig_capacity_kb:.2f}KB")
        
        # 尝试不同的水印尺寸，从大到小
        possible_sizes = [128, 96, 80, 64, 56, 48, 40, 32, 28, 24, 20, 16, 12, 10, 8]
        
        wm_shape = None
        resized_wm_path = None
        successful_embed = False
        
        for target_size in possible_sizes:
            wm_size_kb = (target_size * target_size * 3) / 1024
            print(f"尝试水印尺寸: {target_size}x{target_size} (预计{wm_size_kb:.2f}KB)")
            
            # 转换为RGB并调整尺寸
            wm_resized = wm_img.convert('RGB')
            wm_resized.thumbnail((target_size, target_size), Image.Resampling.LANCZOS)
            
            # 创建正方形画布
            new_wm = Image.new('RGB', (target_size, target_size), (255, 255, 255))
            offset = ((target_size - wm_resized.width) // 2, 
                     (target_size - wm_resized.height) // 2)
            new_wm.paste(wm_resized, offset)
            
            # 保存调整后的水印
            temp_wm_path = os.path.join(UPLOAD_FOLDER, f'wm_temp_{uuid.uuid4()}.png')
            new_wm.save(temp_wm_path)
            
            # 实际尝试嵌入
            try:
                test_output = os.path.join(UPLOAD_FOLDER, f'test_{uuid.uuid4()}.png')
                bwm_test = WaterMark(password_wm=1, password_img=1)
                bwm_test.read_img(original_path)
                bwm_test.read_wm(temp_wm_path)
                bwm_test.embed(test_output)
                
                # 嵌入成功！
                print(f"✓ 成功！使用尺寸: {target_size}x{target_size}")
                del bwm_test
                
                # 删除测试文件
                cleanup_file_immediately(test_output)
                
                # 保存成功的水印
                resized_wm_path = temp_wm_path
                wm_shape = (target_size, target_size)
                successful_embed = True
                break
                
            except Exception as e:
                print(f"✗ 尺寸 {target_size}x{target_size} 失败: {str(e)}")
                cleanup_file_immediately(temp_wm_path)
                continue
        
        if not successful_embed:
            cleanup_file_immediately(watermark_path)
            cleanup_file_immediately(original_path)
            return jsonify({
                'success': False, 
                'error': f'原图容量不足（约{orig_capacity_kb:.2f}KB），无法嵌入图片水印。建议：\n1. 使用更大的原图（推荐至少800x800像素）\n2. 或使用文字水印功能'
            })
        
        # 生成输出文件名
        output_filename = f'embedded_image_{uuid.uuid4()}.png'
        output_path = os.path.join(OUTPUT_FOLDER, output_filename)
        
        # 嵌入图片水印
        try:
            bwm = WaterMark(password_wm=1, password_img=1)
            bwm.read_img(original_path)
            bwm.read_wm(resized_wm_path)
            bwm.embed(output_path)
            
            # 保存水印尺寸信息
            watermark_info[output_filename] = {
                'type': 'image',
                'wm_shape': list(wm_shape)
            }
            save_watermark_info(watermark_info)
            
            # 释放 WaterMark 对象
            del bwm
            
            # 将水印信息写入图片元数据
            embed_metadata(output_path, 'image', f'{wm_shape[0]},{wm_shape[1]}')
            
            print(f"✓ 水印嵌入成功！尺寸: {wm_shape[0]}x{wm_shape[1]}")
            
        except Exception as e:
            cleanup_file_immediately(watermark_path)
            cleanup_file_immediately(resized_wm_path)
            cleanup_file_immediately(original_path)
            return jsonify({'success': False, 'error': f'嵌入失败: {str(e)}'})
        
        # 清理临时文件
        cleanup_file_immediately(watermark_path)
        cleanup_file_immediately(resized_wm_path)
        cleanup_file_immediately(original_path)
        
        return jsonify({
            'success': True,
            'output_path': f'/output/{output_filename}',
            'wm_shape': f'{wm_shape[0]}x{wm_shape[1]}'
        })
        
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})


@app.route('/extract', methods=['POST'])
def extract():
    """提取水印"""
    try:
        image_file = request.files.get('image')
        
        if not image_file:
            return jsonify({'success': False, 'error': '缺少图片文件'})
        
        # 保存上传的图片
        input_path = os.path.join(UPLOAD_FOLDER, f'extract_{uuid.uuid4()}.png')
        image_file.save(input_path)
        
        # 首先尝试从图片元数据中读取水印信息
        wm_info = extract_metadata(input_path)
        
        if wm_info:
            print(f"从元数据读取到水印信息: {wm_info}")
        
        # 如果元数据中没有，再尝试从文件名查找
        if not wm_info:
            original_filename = image_file.filename
            wm_info = watermark_info.get(original_filename, None)
            if wm_info:
                print(f"从文件名查找到水印信息: {wm_info}")
        
        # 如果有存储的信息，直接使用对应的提取方法
        if wm_info:
            if wm_info['type'] == 'image':
                try:
                    bwm = WaterMark(password_wm=1, password_img=1)
                    output_wm_filename = f'extracted_{uuid.uuid4()}.png'
                    output_wm_path = os.path.join(OUTPUT_FOLDER, output_wm_filename)
                    
                    wm_shape = tuple(wm_info['wm_shape'])
                    print(f"使用尺寸提取图片水印: {wm_shape}")
                    
                    bwm.extract(
                        filename=input_path,
                        wm_shape=wm_shape,
                        out_wm_name=output_wm_path
                    )
                    del bwm
                    
                    if os.path.exists(output_wm_path):
                        cleanup_file_immediately(input_path)
                        return jsonify({
                            'success': True,
                            'type': 'image',
                            'image_path': f'/output/{output_wm_filename}'
                        })
                except Exception as e:
                    print(f"图片提取失败: {e}")
            
            elif wm_info['type'] == 'text':
                try:
                    bwm = WaterMark(password_img=1, password_wm=1)
                    wm_extract = bwm.extract(input_path, wm_shape=wm_info['wm_length'], mode='str')
                    del bwm
                    cleanup_file_immediately(input_path)
                    return jsonify({
                        'success': True,
                        'type': 'text',
                        'content': wm_extract
                    })
                except Exception as e:
                    print(f"文字提取失败: {e}")
        
        # 如果没有存储信息，先尝试图片水印
        try:
            bwm = WaterMark(password_wm=1, password_img=1)
            sizes = [(64, 64), (128, 128), (96, 96), (32, 32), (48, 48)]
            
            for size in sizes:
                try:
                    output_wm_filename = f'extracted_{uuid.uuid4()}.png'
                    output_wm_path = os.path.join(OUTPUT_FOLDER, output_wm_filename)
                    
                    bwm.extract(
                        filename=input_path,
                        wm_shape=size,
                        out_wm_name=output_wm_path
                    )
                    
                    if os.path.exists(output_wm_path):
                        try:
                            test_img = Image.open(output_wm_path)
                            test_img.verify()
                            del bwm
                            cleanup_file_immediately(input_path)
                            return jsonify({
                                'success': True,
                                'type': 'image',
                                'image_path': f'/output/{output_wm_filename}'
                            })
                        except:
                            os.remove(output_wm_path)
                            continue
                except Exception as e:
                    print(f"尺寸 {size} 提取失败: {e}")
                    continue
            del bwm
        except Exception as e:
            print(f"图片提取失败: {e}")
        
        # 最后尝试提取文字水印
        try:
            bwm = WaterMark(password_img=1, password_wm=1)
            
            for wm_length in [128, 256, 512, 1024, 64, 2048]:
                try:
                    wm_extract = bwm.extract(input_path, wm_shape=wm_length, mode='str')
                    if wm_extract:
                        printable_count = sum(1 for c in wm_extract if c.isprintable() or c in '\n\r\t')
                        if len(wm_extract) > 0 and printable_count / len(wm_extract) > 0.5:
                            del bwm
                            cleanup_file_immediately(input_path)
                            return jsonify({
                                'success': True,
                                'type': 'text',
                                'content': wm_extract
                            })
                except:
                    continue
            del bwm
        except Exception as e:
            print(f"文字提取失败: {e}")
        
        cleanup_file_immediately(input_path)
        return jsonify({
            'success': False,
            'error': '无法提取水印，请确保图片包含水印且参数正确'
        })
        
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})


@app.route('/output/<filename>')
def download_file(filename):
    """下载生成的文件"""
    return send_from_directory(OUTPUT_FOLDER, filename)


if __name__ == '__main__':
    print("=" * 50)
    print("🔐 隐形水印工具已启动")
    print("=" * 50)
    print("📍 服务器地址: http://localhost:5000")
    print("🗑️  自动清理: 文件将在5分钟后自动删除")
    print("=" * 50)
    app.run(debug=True, port=5000)
